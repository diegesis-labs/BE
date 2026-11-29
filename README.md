# Diegesis BE

Diegesis는 소설의 분위기에 맞는 음악을 재생해 주는 전자책 플랫폼이며, 이 레포는 그 백엔드입니다. 프론트엔드와 AI 파이프라인은 각각 별도의 레포([FE](https://github.com/diegesis-labs/FE), [AI](https://github.com/diegesis-labs/AI))에 있습니다.

## 현재 상태

지금은 1차 마일스톤(MVP)을 위한 설계 문서, 개발 도구와 작업 절차, 그리고 로그인까지 갖춘 서버가 준비되어 있습니다. 서버와 데이터베이스를 로컬에서 띄울 수 있고, 서버에는 헬스체크, Google 로그인, 로그아웃, 내 정보 조회(`GET /api/me`)가 있습니다. 로그인은 허용 목록에 있는 사람만 할 수 있습니다. 책, 선곡 같은 기능은 아직 구현하지 않았습니다.

## 개발 환경

먼저 [Docker Desktop](https://www.docker.com/products/docker-desktop/)을 설치하고 켜 둡니다. 검사 명령의 통합 테스트가 Docker로 데이터베이스를 띄우기 때문입니다. 그다음 아래 명령을 실행합니다.

```bash
uv sync             # Python과 개발 도구를 설치합니다.
scripts/check.sh    # 린트, 서식, 타입, 테스트를 검사합니다.
```

코드를 쓸 때 지키는 규칙은 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)에, 에이전트에게 구현을 맡기는 절차는 [docs/HARNESS.md](docs/HARNESS.md)에 있습니다.

## 로컬에서 서버 띄우기

docker compose로 데이터베이스, 마이그레이션, 서버를 함께 띄웁니다. 아래 명령은 레포의 최상위 폴더에서 실행하며, 포트를 바꾸는 명령을 빼면 macOS의 터미널과 Windows의 PowerShell에서 똑같이 쓸 수 있습니다.

```bash
docker compose --env-file .env.local up --build -d --wait   # 이미지를 빌드하고 데이터베이스, 마이그레이션, 서버를 띄운 뒤 서버가 응답할 때까지 기다립니다.
```

`--env-file .env.local`은 compose가 레포 최상위의 `.env.local`에서 값을 읽게 합니다. compose는 이름이 `.env`인 파일만 저절로 읽기 때문입니다. `.env.local`이 아직 없으면 compose가 그 파일을 찾지 못해 실패하므로, 그때에는 `--env-file .env.local`을 빼고 띄우며 서버는 기본값으로 뜹니다.

처음 띄울 때, 그리고 코드를 바꾼 뒤에 이 명령을 씁니다. `--build`가 지금 레포에 있는 코드로 이미지를 다시 빌드하므로, 코드를 바꾼 뒤에 이 옵션을 빼면 바꾸기 전의 코드로 서버가 뜹니다. 처음 띄울 때에는 베이스 이미지를 받고 의존성을 설치하느라 몇 분이 걸립니다.

명령이 끝나면 브라우저에서 아래 주소를 열어 서버가 떠 있는지 확인합니다.

| 주소 | 보이는 것 |
| --- | --- |
| http://localhost:8080/api/health | 헬스체크의 응답입니다. `{"status":"ok"}`가 보이면 서버가 떠 있는 것입니다. |
| http://localhost:8080/api/docs | API 문서 화면입니다. 지금 있는 엔드포인트를 보고 직접 요청을 보내 볼 수 있습니다. 다만 로그아웃처럼 상태를 바꾸는 요청은 출처 확인 때문에 이 주소의 화면에서 보내면 `403 ORIGIN_MISMATCH`로 거절됩니다([API.md 2.4절](docs/API.md#24-상태를-바꾸는-요청의-출처-확인)). 그런 요청은 프론트엔드의 개발 서버가 백엔드로 넘겨 주는 주소의 화면(http://localhost:5173/api/docs)에서 보냅니다. |

그 밖에 자주 쓰는 명령은 다음과 같습니다.

```bash
docker compose ps -a                # 서비스마다 상태를 봅니다.
docker compose logs --tail 50 api   # 서버의 로그 가운데 마지막 50줄을 봅니다.
docker compose logs migrate         # 마이그레이션의 로그를 봅니다. 서버가 뜨지 않을 때 먼저 확인합니다.
docker compose down                 # 서버와 데이터베이스를 내립니다. 데이터베이스의 데이터는 남습니다.
```

서버의 로그에는 compose가 서버의 상태를 확인하려고 몇 초마다 보내는 헬스체크 요청이 함께 찍힙니다. 그래서 로그가 금방 길어지므로 `--tail`로 마지막 몇 줄만 보는 것이 편합니다.

`docker compose ps -a`를 실행하면 `migrate` 서비스가 `Exited (0)`, 곧 종료된 상태로 보이며, 이것이 정상입니다. `migrate`는 서버와 같은 이미지로 마이그레이션을 한 번 실행하고 끝나는 서비스이고, 서버는 이 서비스가 성공한 뒤에야 뜹니다([docs/ADR.md](docs/ADR.md#adr-015-로컬-실행-구성과-헬스체크)의 ADR-015). 종료 코드가 0이 아니라면 마이그레이션이 실패한 것이므로 `docker compose logs migrate`로 원인을 봅니다.

### 데이터베이스의 데이터

데이터베이스의 데이터는 Docker 볼륨에 저장되므로, `docker compose down`으로 내렸다가 다시 띄워도 그대로 남아 있습니다. 데이터까지 모두 지우고 빈 데이터베이스에서 다시 시작하려면 아래 명령을 씁니다. 지운 데이터는 되돌릴 수 없습니다.

```bash
docker compose down -v        # 서버와 데이터베이스를 내리고, 데이터베이스의 데이터까지 지웁니다.
```

### 포트가 이미 쓰이고 있을 때

서버는 8080 포트로, 데이터베이스는 5432 포트로 띄웁니다. 로컬에 설치한 PostgreSQL처럼 다른 프로그램이 그 포트를 쓰고 있어서 띄우지 못하면, `API_PORT`와 `DB_PORT`로 포트를 바꿉니다. 환경변수를 넘기는 문법은 셸마다 다르므로, 쓰는 셸에 맞는 명령을 고릅니다.

```bash
# macOS의 터미널(zsh, bash)
API_PORT=8081 DB_PORT=5433 docker compose --env-file .env.local up --build -d --wait   # 서버를 8081 포트로, 데이터베이스를 5433 포트로 띄웁니다.
```

```powershell
# Windows의 PowerShell
$env:API_PORT="8081"; $env:DB_PORT="5433"; docker compose --env-file .env.local up --build -d --wait   # 서버를 8081 포트로, 데이터베이스를 5433 포트로 띄웁니다.
```

포트를 바꿨다면 위에서 확인한 주소의 `8080`도 바꾼 값으로 고쳐서 엽니다. 컨테이너끼리는 Docker 안의 주소로 닿으므로, 포트를 바꾸더라도 서버의 설정은 고치지 않아도 됩니다. 그리고 macOS의 터미널에서는 이렇게 넘긴 값이 그 명령 한 번에만 적용되므로 다시 띄울 때에도 같이 적어야 하며, PowerShell에서는 그 창을 닫을 때까지 값이 유지됩니다.

### 알아 둘 것

- **compose는 `--env-file .env.local`로 받은 `.env.local`에서 `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` 세 값만 서버에 넘깁니다.** `DATABASE_URL` 같은 나머지 값은 넘기지 않으므로, `.env.local` 없이 띄워도 서버는 뜨지만 Google 로그인은 되지 않습니다. 자세한 것은 [docs/CONFIGURATION.md](docs/CONFIGURATION.md#2-처음-시작할-때) 2절에 있습니다.
- **이미지는 compose로만 빌드합니다.** `docker build`를 직접 쓰지 않습니다. `docker build`로 만든 이미지가 로컬 이미지 저장소에 실리는지는 각자의 Docker builder 설정에 따라 다르지만, compose는 그 설정과 관계없이 이미지를 싣기 때문입니다([docs/ADR.md](docs/ADR.md#adr-015-로컬-실행-구성과-헬스체크)의 ADR-015). 자세한 규칙은 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#1-개발-환경-준비) 1절에 있습니다.
- **CPU 아키텍처에 맞춰 따로 설정할 것은 없습니다.** compose는 각자의 컴퓨터에서 그 컴퓨터의 CPU 아키텍처로 이미지를 빌드하므로, Apple Silicon Mac과 Windows에서 같은 명령을 그대로 쓰면 됩니다. Docker Hub에는 CI가 `linux/amd64` 이미지만 올리지만, 그 이미지는 배포 환경에서 받는 것이므로 로컬 개발에는 받지 않습니다([docs/ADR.md](docs/ADR.md#adr-014-ci-검사와-컨테이너-이미지)의 ADR-014).

## 허용 목록에 사람 넣고 빼기

서비스는 허용 목록에 이메일이 있는 사람만 쓸 수 있습니다. 허용 목록은 데이터베이스의 `allowed_emails` 테이블이며, 관리 API가 없으므로 아래 SQL로 직접 넣고 뺍니다([docs/ADR.md](docs/ADR.md#adr-024-허용-목록의-관리와-확인)의 ADR-024). 바꾼 내용은 서버를 다시 띄우지 않아도 다음 요청부터 적용됩니다.

로컬에서는 compose로 띄운 데이터베이스에 아래 명령으로 접속합니다. 접속한 뒤 SQL을 입력하고, `\q`로 빠져나옵니다.

```bash
docker compose exec db psql -U diegesis -d diegesis
```

SQL 한 줄만 실행할 때에는 `-c`를 씁니다. 예를 들어 자기 자신을 관리자로 넣으려면 다음과 같이 실행합니다. 이 명령은 macOS의 터미널과 Windows의 PowerShell에서 똑같이 쓸 수 있습니다.

```bash
docker compose exec db psql -U diegesis -d diegesis -c "INSERT INTO allowed_emails (email, role) VALUES (lower('me@example.com'), 'admin') ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;"
```

자주 쓰는 SQL은 다음과 같습니다. 이메일은 소문자로만 저장되므로 언제나 `lower()`로 감쌉니다. 역할은 `user`와 `admin` 가운데 하나입니다.

```sql
-- 한 사람을 넣습니다. 이미 있으면 역할만 바꿉니다.
INSERT INTO allowed_emails (email, role)
VALUES (lower('reader@example.com'), 'user')
ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;

-- 여러 사람을 한 번에 넣습니다. 이미 있는 사람은 건너뜁니다.
INSERT INTO allowed_emails (email, role)
VALUES (lower('tester1@example.com'), 'user'),
       (lower('tester2@example.com'), 'user')
ON CONFLICT (email) DO NOTHING;

-- 역할을 바꿉니다.
UPDATE allowed_emails SET role = 'admin' WHERE email = lower('reader@example.com');

-- 한 사람을 뺍니다. 그 사람의 로그인 상태도 같은 트랜잭션에서 함께 지웁니다.
-- 그 사람은 다음 요청부터 막히고, 다시 로그인하려 하면 허용 목록 밖이라는 안내를 받습니다.
BEGIN;
DELETE FROM login_sessions
WHERE user_id IN (SELECT id FROM users WHERE email = lower('reader@example.com'));
DELETE FROM allowed_emails WHERE email = lower('reader@example.com');
COMMIT;

-- 허용 목록을 봅니다.
SELECT email, role, created_at FROM allowed_emails ORDER BY created_at;
```

허용 목록에서 뺐다가 다시 넣은 사람은 다시 로그인해야 합니다. 백엔드는 그 사람이 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태를 받아들이지 않기 때문입니다([docs/ADR.md](docs/ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)의 ADR-027). 역할만 바꾸는 SQL은 로그인 상태에 영향을 주지 않습니다.

운영 환경의 데이터베이스에도 같은 SQL을 씁니다. 운영에서는 이 SQL을 Neon 콘솔의 SQL Editor에서 실행하며, 그 방법은 [운영의 허용 목록](#운영의-허용-목록)에 있습니다.

## 로컬에서 Google 로그인 점검하기

백엔드 담당자는 프론트엔드 레포 없이 로컬에서 실제 Google 계정으로 로그인과 로그아웃을 끝까지 확인할 수 있습니다. 점검 스크립트(`scripts/login_check.py`)는 프론트엔드의 개발 서버를 흉내 내는 대역 서버를 `FRONTEND_URL`에 띄우고, 사람이 할 일을 차례로 안내합니다. 사람은 자기 브라우저의 게스트 창에서 대역 서버의 화면을 열어 안내대로 버튼을 누르고, Google 화면에서 계정을 고릅니다. 스크립트는 브라우저를 열거나 조작하지 않고, 대역 서버를 지나가는 요청과 응답으로 브라우저의 상태를 봅니다. 이렇게 점검하는 이유는 [docs/ADR.md](docs/ADR.md#adr-026-로컬에서-실제-google-로그인을-점검하는-방법)의 ADR-026과 [ADR-031](docs/ADR.md#adr-031-로컬-로그인-점검에서-브라우저를-다루는-방법)에 있습니다.

### 준비할 것

- 로컬의 돌아올 주소 `http://localhost:5173/api/auth/google/callback`을 등록한 Google OAuth 클라이언트의 ID와 비밀값. 주소를 등록하는 곳은 [docs/INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절에 있습니다.
- 실제 Google 계정 두 개. 계정 A는 허용 목록에 넣고, 계정 B는 넣지 않습니다.
- 게스트 창을 열 수 있는 브라우저. Chrome에서는 오른쪽 위의 프로필 메뉴에서 '게스트'를 고르면 게스트 창이 열립니다.
- 켜 둔 Docker Desktop.
- [개발 환경](#개발-환경)의 `uv sync`를 마친 레포.

### 점검하는 순서

아래 명령은 레포의 최상위 폴더에서 실행합니다. 명령의 `a@example.com`과 `b@example.com`은 계정 A와 계정 B의 이메일로 바꿉니다.

**1. `.env.local`을 만듭니다.** 견본을 복사한 뒤 `GOOGLE_CLIENT_ID`와 `GOOGLE_CLIENT_SECRET`을 채웁니다. `FRONTEND_URL`은 `http://localhost:5173` 그대로 둡니다. 서버가 만드는 돌아올 주소와 대역 서버가 뜨는 주소가 모두 이 값을 따르기 때문입니다. `.env.local`은 커밋하지 않습니다.

```bash
cp .env.example .env.local   # 견본을 복사해 .env.local을 만듭니다.
```

**2. compose로 서버를 띄웁니다.** `.env.local`을 바꾼 뒤에는 이 명령으로 다시 띄워야 서버가 새 값을 받습니다. 8080이나 5432 포트를 다른 프로그램이 쓰고 있으면 [포트가 이미 쓰이고 있을 때](#포트가-이미-쓰이고-있을-때)대로 띄우고, 4번의 점검 스크립트에도 같은 `API_PORT`와 `DB_PORT`를 환경변수로 넘깁니다.

```bash
docker compose --env-file .env.local up --build -d --wait   # 데이터베이스, 마이그레이션, 서버를 띄웁니다. 서버는 .env.local의 세 값을 받습니다.
```

**3. 계정 A를 허용 목록에 `user`로 넣습니다.** 계정 B는 넣지 않습니다. 이 SQL의 뜻과 다른 SQL은 [허용 목록에 사람 넣고 빼기](#허용-목록에-사람-넣고-빼기)에 있습니다.

```bash
docker compose exec db psql -U diegesis -d diegesis -c "INSERT INTO allowed_emails (email, role) VALUES (lower('a@example.com'), 'user') ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;"   # 계정 A를 user로 넣습니다.
```

**4. 점검 스크립트를 실행합니다.** 프론트엔드의 개발 서버가 5173 포트를 쓰고 있으면 끄고 실행합니다. 대역 서버가 그 포트에 떠야 하기 때문입니다.

```bash
uv run python scripts/login_check.py --allowed-email a@example.com --denied-email b@example.com   # 계정 A의 로그인과 로그아웃, 계정 B의 로그인 시도를 차례로 점검합니다.
```

**5. 스크립트의 안내대로 게스트 창에서 버튼을 누릅니다.** 스크립트는 `>>>`로 시작하는 줄로 할 일을 하나씩 알려 주고, 그 요청이 대역 서버를 지나가면 그 시점의 상태를 출력한 뒤 다음 할 일을 알려 줍니다. 대역 서버의 화면에는 [Google로 로그인], [내 정보 확인], [로그아웃]의 세 버튼이 있으며, 버튼은 프론트엔드가 보내는 것과 같은 요청을 보냅니다. 안내하는 순서는 다음과 같습니다.

| 점검 | 할 일 |
| --- | --- |
| 점검 1 (계정 A) | 새 게스트 창에서 `http://localhost:5173/`을 열고 [내 정보 확인]을 누릅니다. |
| | [Google로 로그인]을 누르고 Google 화면에서 계정 A를 고릅니다. |
| | 첫 화면으로 돌아오면 [내 정보 확인]을 누릅니다. |
| | [로그아웃]을 누릅니다. 화면이 로그아웃한 뒤 내 정보를 한 번 더 확인합니다. |
| 점검 2 (계정 B) | 열려 있는 게스트 창을 모두 닫고, 새 게스트 창에서 `http://localhost:5173/`을 열고 [내 정보 확인]을 누릅니다. |
| | [Google로 로그인]을 누르고 Google 화면에서 계정 B를 고릅니다. |
| | 허용 목록 밖 안내 주소로 돌아오면 [내 정보 확인]을 누릅니다. |

게스트 창을 쓰는 이유는 점검마다 쿠키가 없는 브라우저에서 시작해야 하고, 점검에 쓴 Google 계정의 로그인이 평소의 브라우저 프로필에 남지 않아야 하기 때문입니다. 게스트 창은 모두 닫으면 쿠키와 Google의 로그인이 지워집니다. 비밀번호를 물으면 게스트 창에서 직접 넣습니다. 스크립트는 Google 화면에 아무것도 입력하지 않고, 비밀번호를 받지도 않습니다.

스크립트는 할 일마다 그 요청이 대역 서버를 지나가기를 최대 5분 기다립니다. 5분 안에 지나가지 않으면 무엇을 기다렸는지(그때까지 표와 다른 것이 있었으면 그것도) 보여 주고 끝나므로, 처음부터 다시 돌립니다. 이때 점검 전의 테이블 상태가 바뀌어 있으면 스크립트가 상태를 맞추는 SQL을 보여 줍니다.

점검을 마치면 게스트 창을 모두 닫고, `docker compose down`으로 서버를 내립니다.

### 결과를 읽는 법

스크립트는 시점마다 `allowed_emails`, `users`, `login_sessions`의 상태와 브라우저의 상태(주소, 쿠키, 보낸 쿠키, `GET /api/me`의 응답)를 출력합니다. 시점은 계정 A의 로그인 전, 로그인 후, 로그아웃 전, 로그아웃 후와 계정 B의 로그인 전, 로그인 시도 후입니다. 시점마다 기대하는 상태는 [docs/backlog/epic-1/testcase.md](docs/backlog/epic-1/testcase.md#로컬-로그인-점검의-테이블-상태)의 "로컬 로그인 점검의 테이블 상태"에 있습니다. 스크립트도 그 표로 판정해서, 표와 다른 것이 있으면 끝에 모아 보여 주고 0이 아닌 코드로 끝납니다. 다만 `display_name`이 계정 A의 Google 이름인지는 스크립트가 알 수 없으므로, 출력의 `display_name`을 사람이 대조합니다. 종료 코드마다의 뜻은 `uv run python scripts/login_check.py --help`로 봅니다.

출력의 브라우저 상태는 대역 서버가 자신을 지나간 요청과 응답으로 알아낸 것이며, 그것을 표와 견주는 규칙은 같은 testcase.md 절의 안내에 있습니다. 출력의 "보낸 쿠키"는 그 시점의 요청에 브라우저가 실제로 붙인 쿠키의 이름입니다. 결과에 "이번 점검에서 심지 않은" 쿠키가 보이면 새 게스트 창에서 시작했는지 확인합니다. "이번 점검에서 지운" 쿠키가 보이면 브라우저가 백엔드의 지우는 `Set-Cookie`를 받아들이지 않은 것이므로, 새 창으로 다시 하지 말고 그 `Set-Cookie`의 속성(`Path`, `SameSite`, `Secure` 등)을 확인합니다.

쿠키의 값과 `token_hash`의 값은 출력하지 않고, `token_hash`가 쿠키 값의 SHA-256과 같은지만 출력합니다.

스크립트는 점검을 시작하기 전에 서버가 응답하는지, 서버가 Google 클라이언트 ID와 돌아올 주소를 제대로 받았는지, 점검 전의 테이블 상태가 표의 "로그인 전"과 같은지, 5173 포트가 비어 있는지를 확인합니다. 하나라도 어긋나면 점검을 시작하지 않고, 어긋난 것과 고치는 방법을 보여 준 뒤 끝납니다. 점검 전의 테이블 상태가 맞지 않을 때에는 상태를 맞추는 SQL과 데이터베이스에 접속하는 명령을 보여 줍니다. 스크립트는 개발용 데이터베이스를 읽기만 하므로 그 SQL을 직접 실행하지 않습니다. 사람이 그 SQL을 실행한 뒤 스크립트를 다시 돌립니다. 예를 들어 한 번 점검한 계정 A의 `users` 행은 로그아웃한 뒤에도 남아 있으므로, 같은 계정으로 다시 점검하면 스크립트는 그 행을 지우는 SQL을 보여 줍니다.

## 운영

백엔드는 GCP 프로젝트 `diegesis-front`의 Cloud Run 서비스 `diegesis-be`(asia-southeast1)로 돌고, 데이터베이스는 Neon에 있습니다. 운영의 값은 레포 최상위의 `.env.prod`가 원본이며, `main`에 합쳐진 코드는 CI가 운영에 반영합니다. 이 구성은 [docs/INFRA.md](docs/INFRA.md)에, 이렇게 정한 이유는 [docs/ADR.md](docs/ADR.md#adr-034-배포-구성과-운영-설정값의-관리)의 ADR-034에 있습니다.

이 절의 명령은 레포의 최상위 폴더에서 macOS의 터미널로 실행합니다. 명령의 `<…>`는 각자의 값으로 바꿉니다. 이 명령들은 운영의 리소스와 GitHub의 설정을 바꾸므로 사람이 직접 실행하며, 무인 세션(harness)에는 맡기지 않습니다([docs/HARNESS.md](docs/HARNESS.md#5-알려진-한계) 5절). 그리고 `.env.prod`의 값은 비밀값이므로 터미널에 띄우거나 명령의 인자에 넣지 않습니다.

### 운영 환경을 처음 세우기

운영 환경은 한 번만 세웁니다. GCP 프로젝트나 계정을 옮길 때에는 GCP와 GitHub의 단계(2번부터)를 다시 합니다. 먼저 아래를 준비합니다.

- `diegesis-front` 프로젝트의 관리자 계정으로 로그인한 gcloud(`gcloud auth login`)
- 로그인한 Neon CLI(`neon auth`)
- 이 레포의 설정을 바꿀 수 있는 계정으로 로그인한 GitHub CLI(`gh auth login`)
- [개발 환경](#개발-환경)의 `uv sync`를 마친 레포
- `jq`. 6번의 `scripts/cloud-run-deploy.sh`가 Docker Hub의 응답을 읽는 데 씁니다. `command -v jq`로 있는지 보고, 없으면 `brew install jq`로 설치합니다.
- GitHub에 등록된 Docker Hub의 secret과 variable([docs/INFRA.md](docs/INFRA.md#37-자동-배포) 3.7절). `main`의 CI가 이미지를 Docker Hub에 올리고 있어야 합니다.

**1. Neon 프로젝트를 만듭니다.** 조직 ID는 `neon orgs list`로, 프로젝트 ID는 만든 뒤의 출력이나 `neon projects list`로 봅니다.

```bash
neon projects create --name diegesis --region-id aws-ap-southeast-1 --pg-version 19 --org-id <Neon 조직 ID>   # 싱가포르에 로컬과 같은 버전의 PostgreSQL 프로젝트를 만듭니다.
```

그다음 연결 문자열을 `neon connection-string`으로 얻어 `.env.prod`의 `DATABASE_URL`로 넣습니다. 연결 문자열에는 비밀번호가 들어 있으므로 화면에 띄우지 않고, 아래 명령으로 [docs/CONFIGURATION.md](docs/CONFIGURATION.md#32-데이터베이스) 3.2절의 꼴로 바꿔 `.env.prod`의 끝에 바로 더합니다. 이 명령은 `postgresql://`을 `postgresql+asyncpg://`로 바꾸고, `sslmode`와 `channel_binding`이 든 질의 문자열을 `?ssl=require`로 바꿉니다. `.env.prod`에 `DATABASE_URL` 줄이 아직 없을 때 한 번만 실행합니다. 호스트에 `-pooler`가 붙은 주소였다면 6번의 `scripts/prod_env.py`가 이유를 알리고 멈춥니다.

```bash
neon connection-string --project-id <Neon 프로젝트 ID> \
  | sed -E 's#^postgres(ql)?://#DATABASE_URL=postgresql+asyncpg://#; s#\?.*$##; s#$#?ssl=require#' \
  >> .env.prod   # 연결 문자열을 화면에 띄우지 않고 운영의 꼴로 바꿔 .env.prod에 더합니다.
```

**2. GCP의 API를 켭니다.**

```bash
gcloud services enable run.googleapis.com secretmanager.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project diegesis-front
```

**3. 서비스 계정을 만들고 권한을 줍니다.** `be-run`은 서버와 마이그레이션 Job이 쓰는 계정입니다. 이 계정이 시크릿을 읽는 권한은 6번의 `scripts/prod_env.py`가 시크릿마다 줍니다. `be-deploy`는 CI가 쓰는 계정이며, 여기서는 서비스와 Job을 `be-run`으로 돌리는 권한(`be-run`에 대한 `roles/iam.serviceAccountUser`)만 받습니다. Cloud Run을 바꾸는 권한(`roles/run.developer`)은 프로젝트 전체가 아니라 백엔드의 서비스와 Job에만 주므로, 그 둘이 생긴 뒤인 7번에서 줍니다([ADR-037](docs/ADR.md#adr-037-처음-배포의-순서와-운영-자격-증명의-범위)). `diegesis-front`는 프론트엔드와 함께 쓰는 프로젝트이기 때문입니다.

```bash
gcloud iam service-accounts create be-run --project diegesis-front --display-name "Diegesis BE runtime"
gcloud iam service-accounts create be-deploy --project diegesis-front --display-name "Diegesis BE deploy"
gcloud iam service-accounts add-iam-policy-binding be-run@diegesis-front.iam.gserviceaccount.com \
  --project diegesis-front \
  --member serviceAccount:be-deploy@diegesis-front.iam.gserviceaccount.com \
  --role roles/iam.serviceAccountUser
```

**4. Workload Identity Federation을 만듭니다.** CI의 `deploy` job이 서비스 계정의 키 없이 `be-deploy`가 되게 합니다. 풀은 `github`, OIDC 제공자는 `diegesis-be`이며, 이 레포(`diegesis-labs/BE`)의 `main`에서 온 토큰만 받습니다. 마지막 명령의 프로젝트 번호는 `gcloud projects describe`로 그 자리에서 얻으며, 레포에는 적지 않습니다.

```bash
gcloud iam workload-identity-pools create github \
  --project diegesis-front --location global --display-name "GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc diegesis-be \
  --project diegesis-front --location global --workload-identity-pool github \
  --display-name "diegesis-labs/BE" \
  --issuer-uri "https://token.actions.githubusercontent.com" \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
  --attribute-condition "assertion.repository=='diegesis-labs/BE' && assertion.ref=='refs/heads/main'"
gcloud iam service-accounts add-iam-policy-binding be-deploy@diegesis-front.iam.gserviceaccount.com \
  --project diegesis-front \
  --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/projects/$(gcloud projects describe diegesis-front --format='value(projectNumber)')/locations/global/workloadIdentityPools/github/attribute.repository/diegesis-labs/BE"
```

**5. GitHub에 Actions variable을 등록합니다.** CI의 `deploy` job이 이 두 값으로 인증합니다([docs/INFRA.md](docs/INFRA.md#37-자동-배포) 3.7절).

```bash
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo diegesis-labs/BE \
  --body "projects/$(gcloud projects describe diegesis-front --format='value(projectNumber)')/locations/global/workloadIdentityPools/github/providers/diegesis-be"
gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --repo diegesis-labs/BE \
  --body be-deploy@diegesis-front.iam.gserviceaccount.com
```

**6. 처음 배포합니다.** 먼저 `.env.prod`의 나머지 값을 채웁니다. 형식은 [docs/CONFIGURATION.md](docs/CONFIGURATION.md#42-envprod-파일의-예시) 4.2절에, 지금의 `FRONTEND_URL`은 [docs/INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절에 있습니다. 그다음 `main`의 최신 커밋으로 마이그레이션 Job을 만들어 실행하고, 성공하면 서비스를 만듭니다. 명령의 `<커밋>`은 첫 명령이 보여 주는 40자리 커밋이고, `<DOCKERHUB_IMAGE>`는 GitHub variable `DOCKERHUB_IMAGE`의 값(`gh variable list --repo diegesis-labs/BE`)입니다. 그 커밋의 이미지가 Docker Hub에 올라가 있어야 합니다.

```bash
git fetch origin main && git rev-parse origin/main   # main의 최신 커밋을 봅니다.
uv run python -m scripts.prod_env --image docker.io/<DOCKERHUB_IMAGE>:sha-<커밋>   # .env.prod를 확인해 Secret Manager에 올리고, 마이그레이션 Job을 만들어 실행한 뒤 서비스를 만듭니다.
GITHUB_SHA=<커밋> GITHUB_REPOSITORY=diegesis-labs/BE scripts/cloud-run-deploy.sh docker.io/<DOCKERHUB_IMAGE>:sha-<커밋>   # CI와 같은 순서로 한 번 더 반영해 헬스체크를 하고, 서비스의 주소를 출력합니다.
```

`scripts/prod_env.py`는 `.env.prod`가 틀렸으면 아무것도 바꾸지 않고 틀린 키와 이유를 보여 준 뒤 끝납니다. 마이그레이션이 실패하면 서비스를 만들지 않고 끝나므로, 원인을 고친 뒤 같은 명령을 다시 실행합니다. 두 번째 명령은 마이그레이션을 한 번 더 실행하지만, 이미 끝난 마이그레이션은 바꾸는 것이 없습니다. 두 스크립트의 종료 코드와 자세한 동작은 각 파일의 머리 주석에 있습니다.

**7. 배포용 서비스 계정에 서비스와 Job을 바꾸는 권한을 줍니다.** 6번에서 생긴 서비스 `diegesis-be`와 Job `diegesis-be-migrate`에만 `roles/run.developer`를 줍니다.

```bash
gcloud run services add-iam-policy-binding diegesis-be --project diegesis-front --region asia-southeast1 \
  --member serviceAccount:be-deploy@diegesis-front.iam.gserviceaccount.com --role roles/run.developer
gcloud run jobs add-iam-policy-binding diegesis-be-migrate --project diegesis-front --region asia-southeast1 \
  --member serviceAccount:be-deploy@diegesis-front.iam.gserviceaccount.com --role roles/run.developer
```

이 뒤로는 `main`에 합칠 때마다 CI의 `deploy` job이 6번의 두 번째 명령과 같은 순서로 반영합니다. 7번을 마치기 전에 `main`에 합쳐진 커밋이 있으면 그 커밋의 `deploy` job은 권한이 없어서 실패하지만, 6번에서 그 커밋을 반영하면 됩니다.

### 운영의 값을 바꾸기

`.env.prod`를 고친 뒤 아래 명령을 실행합니다.

```bash
uv run python -m scripts.prod_env   # .env.prod를 확인하고, 바뀐 값만 Secret Manager에 새 버전으로 올린 뒤 서비스와 Job에 겁니다.
```

값이 바뀐 키만 새 버전이 되고, 값이 같은 키는 지금의 버전을 그대로 씁니다. 서비스는 새 버전을 가리키는 새 리비전으로 바뀌며, 트래픽이 최신 리비전으로 가고 있으면 곧바로 새 값으로 돕니다. 마이그레이션 Job은 다음 실행부터 새 버전을 씁니다. `.env.prod`가 틀렸으면 아무것도 바꾸지 않고 틀린 키와 이유만 보여 줍니다. gcloud 명령이 중간에 실패해서 멈췄다면 같은 명령을 다시 실행하면 이어서 반영합니다. 이전 리비전으로 트래픽을 옮겨 둔 상태이면 새 리비전은 트래픽을 받지 않으므로, 스크립트는 시크릿과 Job까지 반영한 뒤 트래픽을 돌리는 명령을 알리고 1로 끝나며 다시 실행해도 같습니다. 그때 할 일은 [docs/INFRA.md](docs/INFRA.md#37-자동-배포) 3.7절의 되돌리기에 있습니다.

CI는 운영의 값을 바꾸지 않으므로, `main`에 합쳐도 운영의 값은 그대로입니다. 반대로 이 명령은 서비스와 Job의 이미지를 바꾸지 않습니다. `FRONTEND_URL`을 바꿀 때에는 Google 콘솔에 등록한 돌아올 주소도 함께 바꿉니다([docs/INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절).

### 운영의 허용 목록

운영의 허용 목록도 [허용 목록에 사람 넣고 빼기](#허용-목록에-사람-넣고-빼기)의 SQL로 다룹니다. 그 절의 SQL에서 이메일만 바꿔, Neon 콘솔의 SQL Editor에서 그대로 실행합니다.

1. [Neon 콘솔](https://console.neon.tech)에서 `diegesis` 프로젝트를 엽니다.
2. SQL Editor를 열고, 운영의 `DATABASE_URL`이 가리키는 브랜치와 데이터베이스가 골라져 있는지 확인합니다.
3. SQL을 붙여 넣고 실행합니다. 사람을 뺄 때에는 `BEGIN`부터 `COMMIT`까지를 한 번에 실행합니다.

바꾼 내용은 서버를 다시 띄우지 않아도 다음 요청부터 적용됩니다.

### 운영 로그인 점검하기

운영의 백엔드에서 Google 로그인, `Secure` 쿠키, 상태를 바꾸는 요청의 출처 확인이 동작하는지는 점검 스크립트의 운영 모드(`--prod`)로 확인합니다. 대역 서버는 이 컴퓨터의 `https://localhost:5173`에서 HTTPS로 받고, `/api` 요청을 운영의 Cloud Run 서비스로 HTTPS로 넘깁니다. 테이블의 상태는 Neon을 읽기 전용으로 읽어서 봅니다. 사람이 하는 일은 [로컬에서 Google 로그인 점검하기](#로컬에서-google-로그인-점검하기)와 같고, 주소만 `https://localhost:5173/`입니다. 이렇게 점검하는 이유는 [docs/ADR.md](docs/ADR.md#adr-035-운영-로그인-점검)의 ADR-035에 있습니다.

**준비할 것**

- `.env.prod`의 `FRONTEND_URL=https://localhost:5173`. 이 값을 [운영의 값을 바꾸기](#운영의-값을-바꾸기)대로 운영에 반영해 두어야 합니다.
- `.env.prod`에 넣은 Google OAuth 클라이언트의 돌아올 주소로 등록한 `https://localhost:5173/api/auth/google/callback`. 등록하는 곳은 [docs/INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절에 있습니다.
- mkcert로 만든 `localhost`의 인증서. 아래 명령으로 만들며, 개인 키를 커밋하지 않도록 레포 밖의 폴더에 둡니다.

  ```bash
  brew install mkcert
  mkcert -install                                      # 이 컴퓨터와 브라우저가 mkcert의 인증 기관을 믿게 합니다. 한 번만 합니다.
  mkdir -p ~/.diegesis-tls
  (cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)   # localhost+1.pem과 localhost+1-key.pem을 만듭니다.
  ```

- 실제 Google 계정 두 개. 계정 A는 [운영의 허용 목록](#운영의-허용-목록)에 `user`로 넣고, 계정 B는 넣지 않습니다.
- 게스트 창을 열 수 있는 브라우저와, [개발 환경](#개발-환경)의 `uv sync`를 마친 레포. 5173 포트는 비어 있어야 합니다.

**점검하는 순서**

먼저 운영 백엔드의 주소를 봅니다. 처음 배포할 때 `scripts/cloud-run-deploy.sh`가 출력한 주소와 같습니다.

```bash
gcloud run services describe diegesis-be --project diegesis-front --region asia-southeast1 --format='value(status.url)'   # 운영 백엔드의 주소를 봅니다.
```

그다음 점검 스크립트를 운영 모드로 실행합니다. 명령의 `a@example.com`과 `b@example.com`은 계정 A와 계정 B의 이메일로 바꿉니다. 스크립트는 레포 최상위의 `.env.prod`를 읽으며, 다른 곳에 있으면 `--env-file <경로>`를 붙입니다.

```bash
uv run python scripts/login_check.py --prod \
    --backend-url <운영 백엔드의 주소> \
    --tls-cert ~/.diegesis-tls/localhost+1.pem --tls-key ~/.diegesis-tls/localhost+1-key.pem \
    --allowed-email a@example.com --denied-email b@example.com   # 운영의 백엔드에서 계정 A의 로그인과 로그아웃, 계정 B의 로그인 시도를 차례로 점검합니다.
```

스크립트의 안내대로 게스트 창에서 버튼을 누르는 순서는 로컬의 점검과 같습니다. 점검 전의 테이블 상태가 맞지 않으면 스크립트가 상태를 맞추는 SQL을 보여 주므로, 그 SQL을 Neon 콘솔의 SQL Editor에서 실행한 뒤 스크립트를 다시 돌립니다.

**결과를 읽는 법**

결과를 읽는 법은 로컬의 점검과 같습니다. 시점마다 기대하는 상태는 [docs/backlog/epic-2/testcase.md](docs/backlog/epic-2/testcase.md#운영-로그인-점검의-테이블-상태)의 "운영 로그인 점검의 테이블 상태"에 있으며, 스크립트도 그 표로 판정합니다. 로컬의 표와 다른 점은 두 가지입니다. `diegesis_session` 쿠키와 로그인을 시작할 때 심은 `diegesis_oauth_state` 쿠키에 `Secure`가 붙어야 하고, `expires_at`은 `.env.prod`의 `LOGIN_SESSION_TTL_HOURS`(없으면 336시간)로 봅니다. 운영 모드에서도 스크립트는 쿠키의 값과 데이터베이스의 주소를 출력하지 않으며, 데이터베이스는 호스트 이름만 보여 줍니다.

점검을 마친 뒤의 운영 `FRONTEND_URL`을 언제 바꾸는지는 [docs/INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절에 있습니다.

## 백엔드가 하는 일

- 허용된 사용자가 Google 계정으로 로그인하면 책의 본문을 제공합니다.
- 독자가 페이지를 넘길 때마다 지금 보이는 장면에 어울리는 곡을 골라 줍니다.
- 어떤 장면에 어떤 곡이 나갔고 독자가 어떻게 반응했는지를 기록해서, 평가에 쓸 수 있게 합니다.
- AI 레포가 분석한 결과물을 받아서 검증하고 저장합니다.

## 기술스택

Python, FastAPI, PostgreSQL(pgvector), Docker를 씁니다. 각 기술을 고른 이유는 [docs/ADR.md](docs/ADR.md)에 있습니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/PRD.md](docs/PRD.md) | 왜 만드는지, 무엇을 만드는지 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 전체 구성, 동작 흐름, 데이터 모델, 코드 구조 |
| [docs/ADR.md](docs/ADR.md) | 기술적 결정과 그 이유 |
| [docs/API.md](docs/API.md) | 프론트엔드와 주고받는 요청과 응답의 형식 |
| [docs/AI_CONTRACT.md](docs/AI_CONTRACT.md) | AI 레포가 넘겨주는 결과물의 파일 규격 |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | 설정값의 목록과 바꾸는 방법 |
| [docs/INFRA.md](docs/INFRA.md) | 배포 환경에 관해 정해진 것과 정해야 할 것 |
| [docs/DECISIONS.md](docs/DECISIONS.md) | 제품의 범위와 운영에 관한 결정 |
| [docs/GLOSSARY.md](docs/GLOSSARY.md) | 문서에 나오는 용어의 뜻 |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 개발 환경, 검사 명령, 테스트와 커밋의 규칙 |
| [docs/HARNESS.md](docs/HARNESS.md) | 에이전트에게 구현을 맡기는 절차 |
| [docs/backlog/README.md](docs/backlog/README.md) | 구현할 일의 목록 |

운영에 쓰는 스크립트의 자세한 동작, 종료 코드, 지키는 것은 각 파일의 머리 주석에 있습니다. 쓰는 순서는 [운영](#운영)에 있습니다.

| 스크립트 | 하는 일 |
| --- | --- |
| `scripts/prod_env.py` | `.env.prod`의 값을 확인해 Secret Manager에 올리고, Cloud Run의 서비스와 마이그레이션 Job에 겁니다. 서비스나 Job이 없으면 만듭니다. |
| `scripts/cloud-run-deploy.sh` | 마이그레이션 Job을 실행하고, 성공하면 서비스의 이미지를 바꾼 뒤 헬스체크를 합니다. CI의 `deploy` job이 부릅니다. |
| `scripts/login_check.py` | 실제 Google 계정으로 로그인과 로그아웃을 점검합니다. `--prod`를 주면 운영의 백엔드를 점검합니다. |

## 폴더 구조

```
app/            # 서버 코드. 기능별로 폴더를 나눈다.
migrations/     # 데이터베이스 구조 변경 이력
tests/          # 테스트
scripts/        # 검사 스크립트, harness, 로그인 점검 스크립트, 운영 반영 스크립트(prod_env.py, cloud-run-deploy.sh)
docs/           # 문서
phases/         # harness가 실행한 작업의 기록
.claude/        # Claude Code의 설정, 명령, 스킬
compose.yaml    # 로컬에서 데이터베이스, 마이그레이션, 서버를 함께 띄우는 설정
Dockerfile      # 서버의 컨테이너 이미지를 만드는 방법
.dockerignore   # 이미지를 빌드할 때 넘기지 않을 파일. .env.local과 .env.prod 같은 비밀값을 여기서 뺀다.
alembic.ini     # 마이그레이션 도구(Alembic)의 설정
```

각 폴더의 역할은 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#8-코드-구조)에 자세히 적혀 있습니다.
