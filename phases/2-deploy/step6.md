# Step 6: login-check-prod-tls

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.4(T2.4.2와 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — TC-2.4.3
- `docs/ADR.md` — **ADR-035**, ADR-025(`changeOrigin`), ADR-026
- `docs/backlog/epic-1/testcase.md` — TC-1.7.1
- `scripts/login_check.py` — 모듈 독스트링("실행 방법", "프론트엔드 대역 서버"), `_Backend`, `_StandInServer`, `_StandInHandler`(특히 `_forward`), `FrontendStandIn`, `_http_get`, `preflight`, `run_checks`, `main`, `_parser`의 epilog. 이전 step에서 더한 운영 모드(`--prod`, `--env-file`, `--backend-url`, `resolve_prod_settings`)
- `tests/infra/test_login_check.py` — TC-1.7.1의 테스트(가짜 백엔드를 띄우고 대역 서버로 요청을 보내는 방법)
- `tests/infra/test_login_check_prod.py` — 이전 step에서 만든 운영 모드의 테스트

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

운영 모드의 대역 서버가 HTTPS로 받고, `/api` 요청을 운영의 백엔드로 HTTPS로 넘기게 한다. 점검 전 확인의 요청도 HTTPS로 보낸다. 그리고 운영 모드의 실행 방법을 스크립트의 안내에 적는다.

### 1. 명령의 인자

- `--tls-cert PATH`, `--tls-key PATH`: 대역 서버의 인증서와 개인 키(mkcert로 만든 `localhost`의 것). 운영 모드에서 반드시 필요하고, 로컬 모드에서 주면 인자 오류(2)다.
- 파일을 읽지 못하거나 인증서와 키가 맞지 않으면 "설정을 읽지 못했다"와 고치는 방법(`mkcert -install`과 `mkcert localhost 127.0.0.1`로 만든다)을 출력하고 3으로 끝난다. 키 파일의 내용은 출력하지 않는다.

### 2. 대역 서버 — HTTPS로 받는다

- `FrontendStandIn`이 서버 쪽 TLS 설정(인증서와 키, 또는 그것으로 만든 `ssl.SSLContext`)을 선택 인자로 받는다. 주면 HTTPS로, 안 주면 지금처럼 HTTP로 받는다.
- TLS 핸드셰이크가 요청을 받는 스레드 하나를 붙잡지 않게 한다. 연결을 받는 루프에서 핸드셰이크를 하면, 브라우저가 미리 열어 두고 아무것도 보내지 않는 연결 하나가 대역 서버 전체를 멈춘다. 핸드셰이크는 연결마다의 스레드에서 하고, 실패한 핸드셰이크는 그 연결만 닫는다.
- 대역의 화면과 `Exchange`의 기록, `observe`, 순번은 지금과 같다.

### 3. 넘기기 — HTTPS 백엔드, 인증서를 확인한다

- `_Backend.parse`가 `https://호스트[:포트]`도 받게 한다(포트가 없으면 443). 받는 주소의 규칙(경로, 쿼리, 사용자 정보가 없다)은 같다. 어느 쪽을 받을지는 대역 서버를 만드는 쪽이 정한다(로컬 모드는 http만, 운영 모드는 https만).
- https 백엔드로는 `http.client.HTTPSConnection`으로 넘긴다. 클라이언트 쪽 `ssl.SSLContext`는 주입할 수 있게 하고, 기본값은 `ssl.create_default_context()`다(인증서와 호스트 이름을 확인한다). 테스트는 임시 CA를 믿는 컨텍스트를 넣는다.
- 인증서를 확인하지 못하면 넘기지 않고, 대역 서버는 502와 이유를 돌려준다(그리고 그 `Exchange`를 기록한다). 이유: 믿을 수 없는 서버로 브라우저의 쿠키를 넘기면 안 된다.
- `Host`는 백엔드의 `호스트[:포트]`로 바꾼다(기본 포트이면 포트를 붙이지 않는다). `Origin`, `Referer`, `Cookie`, 메서드, 경로와 쿼리, 본문을 그대로 넘기고, 응답의 `Set-Cookie`를 하나씩 따로 돌려주는 규칙은 TC-1.7.1과 같다.

### 4. 점검 전 확인과 `main`

- `_http_get`이 https 주소에는 HTTPS로 보낸다(같은 기본 컨텍스트로 인증서를 확인한다). 인증서를 확인하지 못하면 닿지 못한 것(None)으로 본다.
- `run_checks`가 운영 모드에서 TLS 설정을 `FrontendStandIn`에 넘기고, 화면을 열라는 안내의 주소가 `https://…`가 되게 한다.
- 모듈 독스트링의 "실행 방법"과 `_parser()`의 description과 epilog에 운영 모드를 더한다. 운영 모드에 필요한 것(값을 채운 `.env.prod`, Google 콘솔에 등록한 `https://localhost:5173/api/auth/google/callback`, mkcert의 인증서, 운영의 허용 목록에 넣은 계정 A)과 실행 예를 적는다. 실행 예:

```bash
uv run python scripts/login_check.py --prod \
    --backend-url https://<서비스 주소>.run.app \
    --tls-cert localhost+1.pem --tls-key localhost+1-key.pem \
    --allowed-email <운영의 허용 목록에 넣은 계정 A> --denied-email <허용 목록에 없는 계정 B>
```

- 독스트링의 "지키는 것"에 운영 모드도 같은 규칙(읽기 전용, 쿠키 값과 자격 증명을 출력하지 않음, 검사와 CI에서 실행하지 않음)을 지킨다는 것과, 백엔드의 인증서를 확인한다는 것을 더한다.

### 5. 테스트 — `tests/infra/test_login_check_prod.py`

- 임시 인증서는 테스트 안에서 `openssl` 명령으로 만든다: 임시 CA 하나, 그 CA가 서명한 `localhost`와 `127.0.0.1`의 인증서 하나(SAN을 넣는다), 그리고 그 CA와 무관한 자체 서명 인증서 하나. 모두 `tmp_path`(또는 모듈 범위의 임시 폴더)에 둔다. `openssl`을 찾지 못하면 건너뛰지 말고 실패한다. 이유: 건너뛴 테스트는 초록으로 보인다.
- **TC-2.4.3**:
  - CA가 서명한 인증서로 HTTPS 가짜 백엔드를 띄우고, 같은 CA를 믿는 클라이언트 컨텍스트로 운영 모드의 대역 서버를 띄운다. 대역 서버에 TC-1.7.1과 같은 요청을 HTTPS로 보낸다. 대역 서버가 HTTPS로 응답하고, 가짜 백엔드가 받은 `Host`가 가짜 백엔드의 주소이며, `Origin`, `Referer`, `Cookie`, 본문, 모든 `Set-Cookie`가 보존되는지 단언한다.
  - 자체 서명 인증서로 띄운 가짜 백엔드로는 넘기지 않는지(가짜 백엔드의 처리기가 요청을 받지 않고, 대역 서버가 502를 돌려주는지) 단언한다.
  - 아무것도 보내지 않는 TCP 연결을 하나 열어 둔 채로 대역 서버에 요청을 보내도 응답이 오는지 단언한다(2절의 핸드셰이크).
  - `_http_get`이 https의 가짜 백엔드에 닿고, 믿을 수 없는 인증서의 백엔드에는 None을 돌려주는지 단언한다.
- `main`의 운영 모드: `--tls-cert`/`--tls-key` 없이 `--prod`를 주면 2, 로컬 모드에서 주면 2, 맞지 않는 키를 주면 3으로 끝나는지 단언한다. 네트워크와 데이터베이스에 닿는 함수는 가짜로 바꾼다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_login_check_prod.py tests/infra/test_login_check.py tests/infra/test_login_check_main.py tests/infra/test_login_check_run.py -v
uv run python scripts/login_check.py --help
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 넘기는 쪽의 컨텍스트에서 인증서 확인을 끄고(`check_hostname=False`, `CERT_NONE`) 넘겨도 초록이면 TC-2.4.3이 틀렸다.
- `Host`를 바꾸지 않거나 `Origin`을 지워도 초록이면 TC-2.4.3이 틀렸다.
- 핸드셰이크를 연결을 받는 루프에서 해도 초록이면 2절의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/2-deploy/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 인증서의 확인을 끄는 옵션(`--insecure` 같은 인자, `check_hostname=False`, `verify_mode=CERT_NONE`, `ssl._create_unverified_context`)을 만들지 마라. 이유: 운영 점검의 목적이 HTTPS를 확인하는 것이고, 믿을 수 없는 서버로 쿠키를 넘기면 안 된다.
- 레포에 인증서나 개인 키를 커밋하지 마라. 테스트의 인증서는 테스트가 돌 때 임시 폴더에 만든다. 이유: 레포는 공개다.
- `cryptography` 같은 의존성을 더하지 마라. 이유: `openssl` 명령과 표준 라이브러리의 `ssl`로 충분하다.
- 점검 스크립트를 `--help` 말고는 실행하지 마라. 운영의 백엔드나 Neon에 접속하지 마라. `mkcert`를 실행하지 마라. 이유: 사람이 MANUAL 점검에서 실행한다. `mkcert -install`은 이 컴퓨터의 신뢰 저장소를 바꾼다.
- 로컬 모드의 동작과 판정, 안내를 바꾸지 마라. Epic 1의 테스트의 단언을 바꾸지 마라. 이유: S2.4의 못 박을 것.
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나 만들지 마라. `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: Epic 전역의 못 박을 것.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
