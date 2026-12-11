# Step 25: spotify-core-helpers

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.8의 T6.8.1과 "못 박을 것"의 첫 항목
- `docs/backlog/epic-6/testcase.md` — S6.8의 머리말, TC-6.8.1
- `docs/API.md` 2.3절(에러 응답의 형식과 표에 없는 상태 코드의 `code`), 4.2절(Google 로그인의 `Set-Cookie` 예시), 4.13절(`POST /api/spotify/connect`의 `Set-Cookie`, `POST /api/spotify/token`의 `502 BAD_GATEWAY`)
- `docs/ADR.md` — **ADR-027**(쿠키의 속성과 `Secure`), **ADR-030**, **ADR-052**(`ErrorKind`와 OpenAPI), **ADR-073**("Spotify 쪽의 다른 실패")
- `app/auth/router.py` — **전체를 읽는다.** `_set_cookie_header`와 그것을 부르는 세 곳(로그인 시작, 결과 처리, 로그아웃)
- `app/core/errors.py` — `ErrorKind`, `INTERNAL_ERROR`, `NOT_AUTHENTICATED`, `NOT_FOUND`, `_HTTP_ERRORS`
- `tests/auth/test_router.py`, `tests/auth/test_router_integration.py` — Google 로그인의 `Set-Cookie`를 확인하는 Epic 1의 테스트(고치지 않는다)
- `tests/core/test_errors.py` — `ErrorKind`의 테스트(`test_error_kind_builds_the_error_and_response_from_the_same_values`, `test_http_401_takes_code_and_message_from_the_gate_error_kind`)
- `tests/support/imports.py` — 파일의 import를 AST로 읽는 도우미

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결의 경로(뒤의 step)가 쓸 공통 층의 두 가지를 준비한다. 쿠키 헤더를 만드는 함수를 Google 로그인의 라우터에서 공통 층으로 옮기고, 오류 `BAD_GATEWAY`를 더한다. Spotify 연결의 `service`와 경로는 이 step에서 만들지 않는다.

테스트를 먼저 쓴다. `app/core/cookies.py`는 그 테스트(`tests/core/test_cookies.py`)가 있어야 쓸 수 있다(TDD 가드).

### `app/core/cookies.py` (새 파일)

```python
def set_cookie_header(name: str, value: str, *, path: str, max_age: int, secure: bool) -> str: ...
```

- `app/auth/router.py`의 `_set_cookie_header`를 **몸통을 바꾸지 않고** 옮긴 것이다. 이름에서 밑줄만 뗀다.
- 돌려주는 값은 `{name}={value}; HttpOnly; SameSite=Lax; Path={path}; Max-Age={max_age}`이고, `secure`가 참이면 맨 뒤에 `; Secure`가 붙는다. 속성의 순서, 구분자(`; `), 대소문자를 바꾸지 않는다.
- 속성을 더하거나 빼지 않는다(`Domain`, `Expires`, `__Host-` 접두사 등). 이유: Google 로그인이 내는 `Set-Cookie`가 글자 하나까지 같아야 한다(ADR-027, ADR-030).
- 이 모듈은 표준 라이브러리 말고는 아무것도 import하지 않는다. 설정을 읽지 않으며, `secure`는 부르는 쪽이 `settings.cookie_secure`로 넘긴다.
- 쿠키를 지우는 헤더(`이름=; Max-Age=0; Path=...`)를 만드는 함수는 이 step에서 더하지 않는다. Google 로그인의 결과 처리가 `diegesis_oauth_state`를 지우는 줄은 지금 그대로 둔다.

### `app/auth/router.py`

- `_set_cookie_header`의 정의를 지우고, `app.core.cookies`의 `set_cookie_header`를 import해서 세 곳(로그인 시작, 결과 처리, 로그아웃)이 그것을 부르게 한다. 넘기는 인자는 지금과 같다.
- 그 밖의 것(경로, 쿠키의 이름과 경로와 수명, 리디렉션 주소, 지우는 헤더)은 고치지 않는다.
- **쿠키 헤더를 만드는 함수는 `app/` 전체에 하나다.** 옛 이름을 남겨 새 함수를 부르게 하는 껍데기도 두지 않는다.

### `app/core/errors.py`

```python
BAD_GATEWAY = ErrorKind(502, "BAD_GATEWAY", "<사람이 읽는 문장>", when="<언제 나가는지>")
```

- 백엔드가 바깥 서비스에 닿지 못했거나 그 서비스가 오류를 응답했을 때 내는 오류다. `message`와 `when`에는 서비스의 이름(Spotify)을 적지 않는다. 이유: 공통 층의 오류이고, 같은 `code`는 앱 전체에서 `ErrorKind` 하나로 정의한다(ADR-052).
- `message`에 실패의 원인이나 바깥 서비스가 준 값을 담지 않는다. 고정된 문장이다.
- `_HTTP_ERRORS`에 `502`를 더해, 상태만으로 `code`가 정해지는 HTTP 예외 `502`도 이 `ErrorKind`의 `code`와 `message`를 쓰게 한다(`401`, `404`, `500`과 같은 방식이다).
- 이 오류를 경로의 문서에 싣는 일(`raises`)은 토큰 경로를 만드는 step이 한다. 이 step이 끝났을 때 OpenAPI 문서는 바뀌지 않는다.

### 테스트

- `tests/core/test_cookies.py`(새 파일) — TC-6.8.1의 앞부분. `unit`.
  - Google 로그인이 쓰던 인자 세 벌을 넘겨, 돌려준 값을 **기대하는 문자열 전체와 글자 그대로** 견준다. 기대하는 문자열은 옮기기 전의 함수가 내던 값이며, 테스트에 리터럴로 적는다(구현을 불러 만들지 않는다).
    - `("diegesis_oauth_state", "s.n.v", path="/api/auth/google", max_age=600, secure=False)` → `diegesis_oauth_state=s.n.v; HttpOnly; SameSite=Lax; Path=/api/auth/google; Max-Age=600`
    - `("diegesis_session", "tok", path="/", max_age=1209600, secure=True)` → `diegesis_session=tok; HttpOnly; SameSite=Lax; Path=/; Max-Age=1209600; Secure`
    - `("diegesis_session", "", path="/", max_age=0, secure=False)` → `diegesis_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0` (로그아웃이 쿠키를 지우는 헤더)
  - Spotify 연결이 쓸 인자도 한 벌 넘긴다: `("diegesis_spotify_state", "st.0b0e7f0a-0000-4000-8000-000000000001", path="/api/spotify", max_age=600, secure=False)` → `diegesis_spotify_state=st.0b0e7f0a-0000-4000-8000-000000000001; HttpOnly; SameSite=Lax; Path=/api/spotify; Max-Age=600`. `secure=True`이면 `; Secure`가 붙는다(API.md 4.13절).
  - 구조를 AST로 본다.
    - `app/auth/router.py`에 이름에 `cookie_header`가 든 함수의 정의가 없고, 그 파일이 `app.core.cookies`의 `set_cookie_header`를 import한다.
    - `app/` 아래의 모든 Python 파일에서, `HttpOnly`라는 글자가 든 문자열 상수(독스트링과 주석은 세지 않는다)는 `app/core/cookies.py`에만 있다. 같은 함수를 다른 이름으로 한 벌 더 두면 이 단언이 빨개진다.
    - `app/core/cookies.py`는 `app`의 모듈을 import하지 않는다.
- `tests/core/test_errors.py` — `BAD_GATEWAY`의 테스트를 **더한다.** 이미 있는 테스트 함수는 고치지 않는다.
  - `BAD_GATEWAY`의 상태가 `502`, `code`가 `BAD_GATEWAY`다. `BAD_GATEWAY.error()`를 던지는 경로의 응답과 `BAD_GATEWAY.response()`의 본문이 정확히 `code`와 `message`만 가진다(`detail`이 없다).
  - `HTTPException(502)`를 던지는 경로의 응답이 `BAD_GATEWAY`의 `code`와 `message`다.
- **Epic 1의 테스트(`tests/auth/`)는 한 글자도 고치지 않는다.** 고쳐야 통과한다면 옮긴 함수가 달라진 것이다. 그래도 통과시키지 못하면 `blocked`로 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_cookies.py tests/core/test_errors.py -v
uv run pytest tests/auth/ tests/test_main_openapi.py tests/test_main_routes.py -v
git diff --exit-code "$(git merge-base main HEAD)" -- tests/auth/     # Epic 1의 로그인 테스트가 이 phase를 시작할 때 그대로다
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 속성의 순서를 바꾸거나(`Path`를 `HttpOnly` 앞으로), `SameSite=lax`처럼 대소문자를 바꾸거나, `Max-Age` 뒤에 `Expires`를 더해도 초록이면 TC-6.8.1이 틀렸다(속성을 하나씩 찾지 않고 문자열 전체를 견준다).
- `secure=False`인데 `Secure`를 붙이거나, `secure=True`인데 붙이지 않아도 초록이면 TC-6.8.1이 틀렸다.
- 기대하는 문자열을 `set_cookie_header`나 옛 함수를 불러 만들어, 구현이 바뀌면 기대값도 함께 바뀌는 테스트이면 TC-6.8.1이 틀렸다.
- `app/auth/router.py`에 `_set_cookie_header`를 그대로 둔 채 `app/core/cookies.py`에 같은 함수를 하나 더 만들어도 초록이면 TC-6.8.1이 틀렸다("같은 함수가 두 곳에 있으면 실패해야 합니다").
- `app/auth/router.py`의 함수 이름만 바꿔(`_cookie` 등) 남겨 두어도 초록이면 TC-6.8.1이 틀렸다(`HttpOnly`가 든 문자열 상수의 위치를 본다).
- `tests/auth/`의 기대값을 고쳐서 통과시켜도 초록이면 이 step은 끝난 것이 아니다(`git diff --exit-code`가 잡는다).
- `BAD_GATEWAY`의 상태를 `500`이나 `503`으로 두거나 `code`를 `SPOTIFY_ERROR`로 두어도 초록이면 `BAD_GATEWAY`의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? (`app/core/cookies.py`가 기능 폴더와 어댑터를 import하지 않는가)
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`app/core/cookies.py`의 `set_cookie_header`의 시그니처, `app/core/errors.py`의 `BAD_GATEWAY`와 그 `message`, `_HTTP_ERRORS`에 더한 것, 새 테스트 파일의 이름, `tests/auth/`를 고치지 않았다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `tests/auth/`의 파일을 고치지 마라. 이유: Epic 1의 테스트가 Google 로그인의 `Set-Cookie`를 지키는 유일한 장치다. 고쳐야 통과한다면 `blocked`로 멈춘다.
- 옮기면서 함수의 동작을 고치지 마라(속성의 추가, 순서의 변경, 값의 인코딩). 이유: Google 로그인의 `Set-Cookie`가 글자 하나까지 같아야 한다.
- 쿠키 헤더를 만드는 코드를 두 곳에 두지 마라. 이유: Google 로그인과 Spotify 연결이 함수 하나를 함께 쓴다(E6 S6.8).
- Google 로그인의 경로, 쿠키의 이름과 경로와 수명, 리디렉션 주소를 바꾸지 마라. 이유: Google 로그인의 동작을 바꾸지 않는다(E6 "못 박을 것 (Epic 전역)").
- `app/spotify/` 아래의 파일, Spotify 연결의 경로, 오류 `SPOTIFY_NOT_CONNECTED`를 이 step에서 만들지 마라. 이유: 뒤의 step의 일이다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰, 쿠키의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 이유: 이 레포는 공개다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 문자열 전체의 비교를 "속성이 들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
