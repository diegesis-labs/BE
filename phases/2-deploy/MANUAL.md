# Epic 2 — 사람이 확인하는 점검표

> **에이전트에게 시키지 마라.** 여기 있는 것은 사람이 직접 보고 체크한다.
> 근거는 `docs/backlog/epic-2/testcase.md`의 `manual` 항목(TC-2.4.5, TC-2.4.6)이다.
> 전부 체크되기 전까지 `execute.py`는 종료 코드 5로 끝난다 — 정상이다.
>
> 두 항목은 운영 모드의 점검 스크립트 한 번의 실행으로 함께 확인한다. 스크립트가 점검 1(계정 A)을 끝낸 뒤 점검 2(계정 B)를 이어서 한다. 점검하는 방법을 정한 이유는 `docs/ADR.md`의 ADR-035에 있다.

## 점검을 준비하는 순서

이 worktree의 최상위 폴더에서 아래 순서대로 한다. 계정 A는 운영의 허용 목록에 넣을 실제 Google 계정이고, 계정 B는 넣지 않을 다른 실제 Google 계정이다. 명령의 `<A>`, `<B>`를 두 계정의 이메일로, `<MAIN>`을 메인 체크아웃의 경로로 바꾼다. `.env.prod`는 메인 체크아웃의 최상위에 둔다. worktree는 PR이 합쳐지면 지워지기 때문이다.

**1. 운영 환경.** README의 "운영 환경을 처음 세우기"대로 Neon 프로젝트, GCP의 API와 서비스 계정, Workload Identity Federation, GitHub의 variables가 준비되어 있어야 한다.

**2. `.env.prod`.** `<MAIN>/.env.prod`에 운영의 값을 채운다. 형식은 `docs/CONFIGURATION.md`에 있다. `FRONTEND_URL`은 `https://localhost:5173`이다. `.env.prod`는 커밋하지 않고, 값을 터미널에 띄우지 않는다.

**3. Google OAuth 클라이언트.** `.env.prod`에 넣은 클라이언트의 승인된 리디렉션 URI에 `https://localhost:5173/api/auth/google/callback`을 더한다(`docs/INFRA.md` 3.5절).

**4. 처음 배포.** 첫 명령이 마이그레이션 Job을 만들어 실행하고, 성공하면 서비스를 만든다. 둘째 명령은 CI와 같은 순서로 한 번 더 반영해 반영 스크립트를 확인한다. `<SHA>`는 `main`의 최신 커밋이고, `<IMAGE>`는 GitHub variable `DOCKERHUB_IMAGE`의 값이다. 마지막 명령이 출력하는 서비스의 주소를 `<BACKEND>`로 쓴다. 그다음 README의 "운영 환경을 처음 세우기" 7번대로 `be-deploy`에 서비스와 Job을 바꾸는 권한을 준다.

```bash
uv run python -m scripts.prod_env --env-file <MAIN>/.env.prod --image docker.io/<IMAGE>:sha-<SHA>
GITHUB_SHA=<SHA> GITHUB_REPOSITORY=diegesis-labs/BE scripts/cloud-run-deploy.sh docker.io/<IMAGE>:sha-<SHA>
```

**5. 운영의 허용 목록.** Neon 콘솔의 SQL Editor에서 README의 "허용 목록에 사람 넣고 빼기"의 SQL로 계정 A를 `user`로 넣는다. 계정 B는 넣지 않는다.

**6. 인증서.** mkcert로 이 컴퓨터가 믿는 `localhost`의 인증서를 만든다. `mkcert -install`은 이 컴퓨터의 신뢰 저장소에 mkcert의 CA를 더한다. 인증서와 개인 키는 커밋하지 않도록 README처럼 레포 밖의 `~/.diegesis-tls`에 만든다.

```bash
brew install mkcert
mkcert -install
mkdir -p ~/.diegesis-tls
(cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)   # localhost+1.pem과 localhost+1-key.pem을 만든다
```

**7. 점검 스크립트.** 프론트엔드의 개발 서버가 5173 포트를 쓰고 있으면 끄고 실행한다. 점검 전 상태가 아래 표의 "로그인 전"과 다르면 스크립트는 점검을 시작하지 않고 상태를 맞추는 SQL을 보여 준 뒤 끝난다. 그 SQL을 Neon의 SQL Editor에서 실행하고 다시 돌린다.

```bash
uv run python scripts/login_check.py --prod --env-file <MAIN>/.env.prod \
    --backend-url <BACKEND> --tls-cert ~/.diegesis-tls/localhost+1.pem --tls-key ~/.diegesis-tls/localhost+1-key.pem \
    --allowed-email <A> --denied-email <B>
```

**8. 게스트 창에서 버튼 누르기.** Epic 1의 점검과 같다. 주소만 `https://localhost:5173/`이다. 새 게스트 창에서 연다(Chrome은 프로필 메뉴의 '게스트'). 스크립트가 `>>>`로 시작하는 줄로 할 일을 하나씩 알려 준다.


| 점검          | 할 일                                                                           |
| ----------- | ----------------------------------------------------------------------------- |
| 점검 1 (계정 A) | 새 게스트 창에서 `https://localhost:5173/`을 열고 \[내 정보 확인\]을 누른다.                     |
|             | \[Google로 로그인\]을 누르고 Google 화면에서 계정 A를 고른다.                                   |
|             | 첫 화면으로 돌아오면 \[내 정보 확인\]을 누른다.                                                 |
|             | \[로그아웃\]을 누른다. 화면이 로그아웃한 뒤 내 정보를 한 번 더 확인한다.                                  |
| 점검 2 (계정 B) | 열려 있는 게스트 창을 모두 닫고, 새 게스트 창에서 `https://localhost:5173/`을 열고 \[내 정보 확인\]을 누른다. |
|             | \[Google로 로그인\]을 누르고 Google 화면에서 계정 B를 고른다.                                   |
|             | `/login?error=NOT_ALLOWED`로 돌아오면 \[내 정보 확인\]을 누른다.                            |


비밀번호를 물으면 게스트 창에서 직접 넣는다. 점검이 끝나면 게스트 창을 모두 닫는다. 운영의 `FRONTEND_URL`은 프론트엔드를 연결할 때까지 그대로 둔다(ADR-035).

## 시점마다 기대하는 상태

아래 두 표는 `docs/backlog/epic-2/testcase.md`의 "운영 로그인 점검의 테이블 상태"를 그대로 옮긴 것이다. Epic 1의 표와 다른 곳은 굵게 적었다. 테이블은 Neon의 운영 데이터베이스다. 스크립트는 표와 다른 것이 있으면 끝에 모아 보여 주고 0이 아닌 코드로 끝나지만, 출력도 직접 읽고 대조한다. 특히 `display_name`이 A의 Google 이름인지는 스크립트가 알 수 없으므로 직접 대조한다.

표의 행은 두 계정의 이메일에 관한 것만 본다. 다만 점검 2의 `login_sessions`는 전체 행의 수도 본다. "그대로"는 바로 앞 시점과 같다는 뜻이다. "브라우저" 칸은 대역 서버를 지난 요청과 응답으로 본다(ADR-031, ADR-032).

**점검 1: 허용된 계정 A의 로그인과 로그아웃 (TC-2.4.5)**


| 시점     | `allowed_emails`                | `users`                                                                                                      | `login_sessions`                                                                                                                                    | 브라우저                                                                                                                                                                                   |
| ------ | ------------------------------- | ------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 로그인 전  | A의 행이 하나 있고, `role`은 `user`입니다. | A의 행이 없습니다.                                                                                                  | A의 행이 없습니다.                                                                                                                                         | 쿠키가 없습니다. `GET /api/me`는 `401`입니다.                                                                                                                                                     |
| 로그인 후  | 그대로입니다.                         | A의 행이 하나 생깁니다. `email`은 소문자이고, `google_sub`는 비어 있지 않으며, `display_name`은 A의 Google 이름이고, `created_at`은 방금입니다. | A의 행이 하나 생깁니다. `token_hash`는 쿠키 값의 SHA-256과 같습니다. `expires_at`은 로그인한 시각에 **`.env.prod`의** `LOGIN_SESSION_TTL_HOURS`(없으면 336시간)를 더한 시각과 1분 안에서 같습니다. | 주소가 `FRONTEND_URL`의 `/`입니다. `diegesis_session` 쿠키에 `HttpOnly`, `SameSite=Lax`, `Path=/`, **`Secure`가 붙습니다.** **로그인을 시작할 때 심은 `diegesis_oauth_state` 쿠키에도 `Secure`가 붙어 있었고,** 지금은 없습니다. |
| 로그아웃 전 | 그대로입니다.                         | 그대로입니다.                                                                                                      | 그대로입니다. `GET /api/me`를 불러도 행이 늘거나 바뀌지 않습니다.                                                                                                         | `GET /api/me`가 `200`이고, 본문의 `email`은 A, `role`은 `user`, `display_name`은 A의 Google 이름입니다.                                                                                               |
| 로그아웃 후 | 그대로입니다.                         | 그대로입니다. 로그아웃은 `users` 행을 지우지 않습니다.                                                                           | A의 행이 없습니다.                                                                                                                                         | 로그아웃의 응답이 `204`입니다. 이것은 **운영의 서버가** 대역 서버를 거친 요청의 출처 확인을 통과시켰다는 뜻이기도 합니다. `diegesis_session` 쿠키가 없고, `GET /api/me`는 `401`입니다.                                                          |


**점검 2: 허용 목록 밖 계정 B의 로그인 시도 (TC-2.4.6)**


| 시점       | `allowed_emails`      | `users`                            | `login_sessions`      | 브라우저                                                                                                                           |
| -------- | --------------------- | ---------------------------------- | --------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| 로그인 전    | B의 행이 없습니다.           | B의 행이 없습니다.                        | 전체 행의 수를 기록합니다.       | 쿠키가 없습니다.                                                                                                                      |
| 로그인 시도 후 | 그대로입니다. B가 들어가지 않습니다. | 그대로입니다. 허용 목록에 없는 계정의 행을 만들지 않습니다. | 전체 행의 수가 로그인 전과 같습니다. | 주소가 `FRONTEND_URL`의 `/login?error=NOT_ALLOWED`입니다. `diegesis_session`과 `diegesis_oauth_state` 쿠키가 없고, `GET /api/me`는 `401`입니다. |


## 운영의 백엔드에서 실제 Google 계정으로 하는 로그인과 로그아웃

- [x] 점검 1(TC-2.4.5): 계정 A로 로그인하고 로그아웃했을 때, 스크립트가 출력한 네 시점(로그인 전, 로그인 후, 로그아웃 전, 로그아웃 후)의 테이블과 브라우저의 상태가 위 "점검 1"의 표와 칸마다 같고, 스크립트가 종료 코드 0으로 끝난다.
  - 테스트로 덮을 수 없는 이유: 실제 Google 계정과 Google 화면의 입력은 사람만 다룰 수 있고, 운영의 Cloud Run과 Secret Manager의 값과 Neon은 검사와 무인 세션이 닿지 않는 곳이다(ADR-035, HARNESS.md 5절).
  - 실행 명령: 위 7번의 명령
  - 관찰한 값(체크한 날짜와 함께 적는다. 이메일, 쿠키 값, `token_hash`의 값, 데이터베이스의 주소는 적지 않는다):
    - 체크한 날짜: 2026-11-29
    - 반영한 이미지(`sha-<커밋>`): `sha-1e8015407d5da6911b11ad43b7709f523b00cab4` (리비전 `diegesis-be-00002-jzs`)
    - 로그인 전:
      - `allowed_emails`: A의 행이 하나 있고 `role=user`
      - `users`: A의 행 없음
      - `login_sessions`: A의 행 없음(전체 0행)
      - 브라우저: 쿠키 없음, `GET /api/me`는 `401`(`NOT_AUTHENTICATED`)
    - 로그인 후:
      - `allowed_emails`: 그대로
      - `users`: A의 행이 하나 생김. `email`은 소문자, `google_sub`는 비어 있지 않음, `created_at`은 2026-11-29T09:44:45Z(방금)
      - `login_sessions`: A의 행이 하나 생김(전체 1행). `token_hash`는 `diegesis_session` 쿠키 값의 SHA-256과 같음(스크립트 판정)
      - `expires_at`: 2026-12-13T09:44:45Z. 로그인한 시각에 336시간을 더한 값과 같음
      - 브라우저: 주소 `https://localhost:5173/`, `diegesis_session`에 `Path=/`, `SameSite=Lax`, `HttpOnly`, `Secure`. `diegesis_oauth_state`는 남아 있지 않음
    - 로그아웃 전:
      - 세 테이블: 그대로(`login_sessions` 전체 1행, `created_at`과 `expires_at`도 같음)
      - 브라우저: `GET /api/me`는 `200`, 본문의 `email`은 A, `role`은 `user`, `display_name`은 A의 Google 이름
    - 로그아웃 후:
      - `allowed_emails`, `users`: 그대로(`users`의 A 행이 남음)
      - `login_sessions`: A의 행 없음(전체 0행)
      - 브라우저: `POST /api/auth/logout`은 `204`, 쿠키 없음, `GET /api/me`는 `401`
    - `display_name`: `users`와 `GET /api/me` 모두 계정 A의 Google 이름과 같다(사람이 대조). 이름은 여기에 적지 않는다
    - 표와 다른 점(없으면 "없음"): 없음. 스크립트의 결과는 "스크립트가 판정하는 칸은 모든 시점에서 testcase.md의 표와 같다"
- [x] 점검 2(TC-2.4.6): 계정 B로 로그인을 시도했을 때, 스크립트가 출력한 두 시점(로그인 전, 로그인 시도 후)의 테이블과 브라우저의 상태가 위 "점검 2"의 표와 칸마다 같다.
  - 테스트로 덮을 수 없는 이유: 위와 같다. 허용 목록 밖의 실제 Google 계정이 Google 로그인을 마치고 돌아오는 경로는 실제 계정으로만 지나간다.
  - 실행 명령: 점검 1과 같은 실행에서 이어진다.
  - 관찰한 값(체크한 날짜와 함께 적는다):
    - 체크한 날짜: 2026-11-29
    - 로그인 전(`login_sessions`의 전체 행 수 포함):
      - `allowed_emails`: B의 행 없음
      - `users`: B의 행 없음
      - `login_sessions`: 전체 0행
      - 브라우저: 쿠키 없음, `GET /api/me`는 `401`
    - 로그인 시도 후:
      - `allowed_emails`: 그대로(B의 행 없음)
      - `users`: B의 행 없음
      - `login_sessions`: 전체 0행(로그인 전과 같음)
      - 브라우저: 주소 `https://localhost:5173/login?error=NOT_ALLOWED`, 쿠키 없음(`diegesis_session`과 `diegesis_oauth_state` 모두 없음), `GET /api/me`는 `401`
    - 표와 다른 점(없으면 "없음"): 없음