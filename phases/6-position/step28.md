# Step 28: spotify-check-script

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.9의 T6.9.1과 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — TC-6.9.1, TC-6.9.2, 그리고 사람이 이 스크립트로 무엇을 하는지 알기 위해 TC-6.9.4
- `phases/6-position/MANUAL.md` — "Spotify 연결과 지정 곡 재생 (TC-6.9.4)". 사람이 이 스크립트의 화면에서 하는 일의 순서와 화면에서 봐야 하는 것이다. **읽기만 하고 고치지 않는다.**
- `docs/API.md` 4.2절(로그인 시작의 주소), 4.13절 — 네 경로의 요청과 응답, **"프론트엔드가 지정 곡을 재생하는 방법"**(화면이 재생하는 방법의 기준이다)
- `docs/ADR.md` — **ADR-026**(로컬 점검의 방법), **ADR-031**(브라우저를 조종하지 않는다), **ADR-073**, **ADR-074**(Spotify는 `localhost`를 돌아올 주소로 받지 않는다)
- `docs/DECISIONS.md` — **D-68**(Spotify 트랙 ID는 사람이 고른 값만 쓴다)
- `scripts/login_check.py` — 맨 위의 독스트링, 대역 서버(`API_PREFIX`, `_PAGE`, `_stand_in_page`, `_StandInServer`, `_StandInHandler`, `FrontendStandIn`), 기록(`Exchange`, `request_target`. **`Exchange.body`에는 JSON 응답의 본문이 그대로 들어 있다**), 설정(`CheckSettings`, `parse_dotenv`, `resolve_settings`, `DOTENV_PATH`, `port_in_use`), `main`
- `tests/infra/test_login_check.py` — 대역 서버의 테스트(가짜 백엔드를 띄우는 방법, `http.client`로 요청을 보내는 방법, `TestBoundaries`), `tests/infra/test_login_check_main.py` — `main`의 테스트가 설정을 임시 폴더의 `.env.local`에서 읽게 하는 방법
- `scripts/make_sample_bundles.py` — `Track`과 `MENTIONED_TRACKS`. 앞 step이 `Gymnopédies: No. 1`과 `Clair de lune`에 Spotify 트랙 ID를 넣었다. 그 값을 담은 필드의 이름을 이 파일에서 확인한다.
- `scripts/make_sample_music_bundle.py` — `scripts/`의 스크립트가 다른 스크립트를 import하는 방법(`if not __package__:`으로 레포 최상위를 `sys.path`에 더한다)
- `pyproject.toml` — `scripts/`도 ruff와 pyright의 검사 대상이다

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

실제 Spotify 계정으로 연결과 재생을 사람이 확인하는 점검 스크립트 `scripts/spotify_check.py`를 만든다. 프론트엔드를 대신하는 대역 서버가 `FRONTEND_URL`에 떠서 `/api` 요청을 백엔드로 넘기고, 사람은 그 화면에서 로그인, Spotify 연결, 토큰 받기, Web Playback SDK로 지정 곡 재생, 연결 끊기를 차례로 한다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트(`tests/infra/test_spotify_check.py`)를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 `scripts/spotify_check.py`를 함께 둔다. `FrontendStandIn`의 새 인자(아래 1번)도 테스트를 먼저 쓴다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패, `NotImplementedError`, 없는 인자의 `TypeError`).
3. 그 상태를 `test(6-position): RED — Spotify 점검 스크립트의 대역 화면과 주소 검사`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### 1. `scripts/login_check.py` — 대역 서버가 화면을 바꿔 받게 한다

`/api` 요청을 넘기는 코드는 이 파일에 있는 것을 그대로 쓴다. 다만 대역 서버는 `/api` 밖의 경로에 로그인 점검의 화면을 내주므로, 화면만 바꿔 넣을 수 있게 인자 하나를 더한다.

```python
class FrontendStandIn:
    def __init__(
        self,
        *,
        listen_host: str,
        listen_port: int,
        backend_url: str,
        observe: Callable[[Exchange], None] | None = None,
        tls: ssl.SSLContext | None = None,
        backend_https: bool = False,
        backend_tls: ssl.SSLContext | None = None,
        page: Callable[[str], str] | None = None,   # 새 인자
    ) -> None: ...
```

- `page`는 요청의 경로와 쿼리(지금 `_stand_in_page`가 받는 값)를 받아 화면의 HTML을 돌려주는 함수다. **주지 않으면 지금과 글자 하나까지 같은 로그인 점검의 화면이 나온다.**
- 고치는 것은 이 인자를 받아 `/api` 밖의 경로의 화면을 만드는 자리까지 넘기는 것뿐이다. 넘기는 코드(`_forward`), 기록(`Exchange`), 설정, 판정, `main`은 고치지 않는다.
- **로그인 점검의 테스트(`tests/infra/test_login_check*.py`)는 한 글자도 고치지 않은 채 통과해야 한다.** 새 인자의 테스트는 이 step의 새 테스트 파일에 쓴다.

### 2. `scripts/spotify_check.py` (새 파일)

실행은 `uv run python scripts/spotify_check.py`이고 **인자가 없다**(로컬 전용이다. 운영 모드를 만들지 않는다). `uv run python -m scripts.spotify_check`로도 실행된다. 다른 스크립트를 import하는 방법은 `scripts/make_sample_music_bundle.py`를 따른다.

```python
@dataclass(frozen=True)
class DesignatedTrack:
    title: str
    artist: str | None
    spotify_track_id: str

def designated_tracks() -> tuple[DesignatedTrack, ...]: ...
def spotify_check_settings(environ: Mapping[str, str], dotenv: Mapping[str, str]) -> CheckSettings: ...
def check_page(address: str) -> str: ...
def exchange_line(exchange: Exchange) -> str: ...
def make_stand_in(
    settings: CheckSettings,
    *,
    listen_port: int | None = None,           # None이면 FRONTEND_URL의 포트. 테스트는 0을 넘긴다
    report: Callable[[str], None] = print,
) -> FrontendStandIn: ...
def main(argv: Sequence[str] | None = None) -> int: ...
```

이름은 바꿔도 되지만, 아래의 다섯 가지 일이 각각 테스트할 수 있는 함수로 나뉘어 있어야 한다.

**재생할 곡 — `designated_tracks`**

- 화면이 재생하는 곡은 **예시 책 묶음에 넣은 Spotify 트랙 ID의 곡**이다. `scripts/make_sample_bundles.py`의 `MENTIONED_TRACKS`를 import해서, Spotify 트랙 ID가 있는 곡만 적힌 순서대로 뽑는다(`Gymnopédies: No. 1`, `Clair de lune`의 둘이다. ID가 없는 `Arirang`은 빠진다).
- **Spotify 트랙 ID를 이 스크립트와 그 테스트에 리터럴로 다시 적지 않는다.** 값이 있는 곳은 `scripts/make_sample_bundles.py` 하나다. 이유: 사람이 고른 값을 두 곳에 적으면 한쪽만 바뀔 수 있고, 지어낸 ID는 다른 곡을 가리킬 수 있다(D-68).
- `MENTIONED_TRACKS`에 Spotify 트랙 ID가 있는 곡이 하나도 없으면(앞 step이 값을 넣지 않았으면) 이 step을 `blocked`로 멈춘다. 값을 지어내지 않는다.

**설정 — `spotify_check_settings`**

- `scripts/login_check.py`의 `resolve_settings`로 `FRONTEND_URL`, `API_PORT`, `DB_PORT`를 정한다(환경변수가 있으면 그것을, 없으면 `.env.local`을, 그것도 없으면 compose의 기본값). 읽는 방법을 한 번 더 만들지 않는다. `.env.local`은 **이 스크립트가 든 체크아웃(worktree)의 최상위 폴더의 것**이다(`scripts/login_check.py`의 `DOTENV_PATH`와 같은 자리). 사람의 점검표가 그 폴더의 `.env.local`을 읽는다고 안내한다.
- 그런 다음 **`FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 `ValueError`를 낸다.** `http://localhost:5173`은 `resolve_settings`를 통과하지만 여기서 막는다. `https://127.0.0.1:5173`도 막는다. 이유: Spotify는 돌아올 주소의 호스트로 `localhost`를 받지 않는다(ADR-074).
- 오류의 문구에는 고치는 방법이 있다. `.env.local`의 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두고 서버를 다시 띄우며(`docker compose --env-file .env.local up --build -d --wait`), 브라우저도 그 주소로 연다는 것이다.
- `.env.local`의 `SPOTIFY_`로 시작하는 값을 읽어 쓰거나 출력하지 않는다. 그 값은 서버가 쓴다.

**화면 — `check_page`**

대역 서버의 `/`(과 `/api` 밖의 모든 경로)에 뜨는 HTML이다. 사람이 위에서 아래로 버튼을 누른다. 의존성 없이 한 파일의 HTML과 스크립트로 쓴다.

| 순서 | 화면이 하는 일 | 기준 |
| --- | --- | --- |
| 1 | Google로 로그인: `/api/auth/google/login`으로 화면을 옮긴다. | API.md 4.2절 |
| 2 | Spotify 연결: `POST /api/spotify/connect`를 부르고, 받은 `authorization_url`을 고치지 않고 `window.location.href`에 넣는다. | API.md 4.13절 |
| 3 | 토큰 받기: `POST /api/spotify/token`을 부르고, 상태 코드와 `expires_at`을 보여 준다. | API.md 4.13절 |
| 4 | 재생 기기 만들기: Web Playback SDK(`https://sdk.scdn.co/spotify-player.js`)의 `Spotify.Player`를 만든다. `getOAuthToken` 콜백에서 `POST /api/spotify/token`으로 받은 `access_token`을 넘긴다. `ready`로 받은 `device_id`를 기억한다. | "프론트엔드가 지정 곡을 재생하는 방법" 1, 2번 |
| 5 | 지정 곡 재생: 곡마다 버튼을 두고, `PUT https://api.spotify.com/v1/me/player/play?device_id={device_id}`에 `Authorization: Bearer {access_token}`과 본문 `{"uris": ["spotify:track:{spotify_track_id}"], "position_ms": 0}`을 보낸다. | 같은 곳 3번 |
| 6 | 연결 끊기: `DELETE /api/spotify/connection`을 부른다. 그 뒤에 3번을 다시 눌러 `404` `SPOTIFY_NOT_CONNECTED`를 본다. | API.md 4.13절 |
| 7 | 끊은 뒤에 2번을 다시 눌러 연결을 시작하고, Spotify의 동의 화면에서 취소해 `/?spotify=denied`로 돌아오는 것을 본다. | API.md 4.13절 |

- **버튼은 어느 것이든 언제든, 몇 번이든 누를 수 있다.** 앞의 순서를 마쳐야 다음 버튼이 켜지는 식으로 막지 않는다. 사람은 토큰을 재생한 뒤에 한 번 더 받고, 연결을 끊은 뒤에도 받으며, 끊은 뒤에 연결을 다시 시작한다(`phases/6-position/MANUAL.md`의 순서 1~9). 화면이 다시 열려도(Spotify에서 돌아오면 화면이 새로 열린다) 모든 버튼이 그대로 쓸 수 있어야 한다.
- **콜백이 돌려보낸 `spotify` 쿼리의 값을 화면에 따로 보여 준다.** `check_page`가 `address`의 쿼리에서 `spotify`의 값을 읽어, `id`가 `spotify-result`인 요소에 그 값(`connected`, `denied`, `not_registered`, `failed`)을 글자로 넣는다. 쿼리에 `spotify`가 없으면 그 요소에 값이 없다는 말(`없음`)을 넣는다. 네 값이 아닌 값도 이스케이프해서 그대로 보여 준다. 이 값은 서버 쪽(`check_page`)에서 넣는다. 그래야 테스트가 HTML만으로 볼 수 있다.
- 토큰의 만료 시각은 받은 `expires_at`의 글자 그대로 보여 주고, 그 옆에 브라우저의 지금 시각을 같은 형식(UTC)으로 보여 준다. 사람이 "한 시간쯤 뒤"인지를 눈으로 견준다.
- **응답이 오류이면 상태 코드 옆에 본문의 `code`를 보여 준다**(예: `404 SPOTIFY_NOT_CONNECTED`, `401 NOT_AUTHENTICATED`, `502 BAD_GATEWAY`). 오류 응답의 형식은 API.md 2.3절이다. 본문의 `code`는 비밀값이 아니다. 본문의 다른 필드는 보여 주지 않는다.
- **재생은 API.md 4.13절의 방법 그대로 한다.** Embed(iframe)와 미리듣기를 쓰지 않고, 백엔드를 거쳐 재생하지 않는다.
- `/api`의 요청은 프론트엔드처럼 상대 경로로, 쿠키를 붙여(`credentials: 'include'`) 보낸다.
- 화면이 보여 주는 것은 **지금 주소(경로와 쿼리)와 `spotify` 쿼리의 값, 응답의 상태 코드와 오류의 `code`, 토큰의 만료 시각(`expires_at`), 재생 기기(`ready`와 `device_id`, `not_ready`, `account_error`를 비롯한 SDK의 오류 이벤트의 종류), 재생 상태(`player_state_changed`의 곡 제목, 멈춤 여부, 위치)**다.
- **화면은 `access_token`, `authorization_url`, 쿠키의 값을 보여 주지 않는다.** `access_token`은 스크립트의 변수에만 두고, 화면의 글자, `console`, `localStorage`, `sessionStorage`, 주소에 넣지 않는다. 응답의 본문을 통째로 화면에 찍지 않는다.
- 주소(`address`)는 HTML로 이스케이프해서 넣는다. 쿼리에 든 글자가 태그로 읽히면 안 된다.
- 곡의 제목, 아티스트, Spotify 트랙 ID는 `designated_tracks()`의 값을 화면에 넣는다.
- 재생은 사람이 버튼을 누르는 조작에서 시작한다(브라우저가 조작 없이 시작하는 재생을 막을 수 있다).

**터미널에 찍는 줄 — `exchange_line`**

- 대역 서버를 지난 요청 하나를 한 줄로 바꾼다. 담는 것은 메서드, 경로(`Exchange.target`. `/api` 아래는 쿼리가 없다), 상태 코드이고, `POST /api/spotify/token`의 `200`이면 본문의 `expires_at`을, 오류 응답(`4xx`, `5xx`)이면 본문의 `code`를 더한다. 콜백이 돌려보낸 `spotify`의 값은 줄에 넣지 않는다. `Exchange`는 응답의 `Location`을 담지 않으며, 그것을 담으려고 `Exchange`를 고치지 않는다. 그 값은 화면이 보여 준다.
- **`Exchange.body`를 통째로 찍지 않고, `Exchange`의 `repr`도 찍지 않는다.** 토큰 응답의 본문에는 `access_token`이, 연결을 시작한 응답의 본문에는 `state`가 든 주소가 있다. 본문에서 꺼내 쓰는 것은 `expires_at`과 오류의 `code` 둘뿐이다. 값이 글자가 아니거나 본문이 그 모양이 아니면 그 값을 넣지 않는다.

**대역 서버 — `make_stand_in`**

- `FrontendStandIn(listen_host=<FRONTEND_URL의 호스트>, listen_port=..., backend_url=settings.backend_url, observe=..., page=check_page)`를 만들어 돌려준다. `observe`는 `exchange_line`으로 만든 줄을 `report`에 넘긴다.
- **`/api`를 넘기는 코드를 이 파일에 쓰지 않는다.** `http.server`, `http.client`, `socketserver`, `urllib.request`, `httpx`를 import하지 않는다. 이유: 넘기는 코드는 `scripts/login_check.py`의 것 하나뿐이어야 한다(E6 S6.9).

**`main`**

1. 설정을 읽는다. 읽지 못하거나 `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 문구를 표준 오류에 찍고 **대역 서버를 띄우지 않은 채** `3`으로 끝난다.
2. `FRONTEND_URL`의 포트가 이미 쓰이고 있으면(`port_in_use`) 프론트엔드의 개발 서버를 끄라는 안내와 함께 `3`으로 끝난다.
3. 대역 서버를 띄우고, 브라우저에서 열 주소(`FRONTEND_URL/`. `localhost`가 아니라 `127.0.0.1`로 연다는 것을 함께 알린다)와 화면에서 할 일의 순서, 끝내는 방법(Ctrl+C)을 찍는다. 사람이 Ctrl+C를 누르면 대역 서버를 내리고 `0`으로 끝난다.
- 스크립트는 브라우저를 열거나 조종하지 않는다(`webbrowser`, Playwright를 쓰지 않는다). 비밀번호나 토큰을 입력받지 않는다(ADR-031).
- `app/`을 import하지 않는다. 이유: 점검 스크립트는 띄운 서버를 바깥에서 보는 도구다.
- 데이터베이스에 접속하지 않는다. `spotify_connections`의 행은 사람이 SQL로 본다(TC-6.9.4).
- 토큰과 쿠키의 값을 출력하거나 파일에 남기지 않는다. 파일을 쓰지 않는다.
- 파일 맨 위의 독스트링에 이 스크립트가 무엇이며 언제 누가 실행하는지(사람이 MANUAL 점검에서 실행하며 `scripts/check.sh`와 CI에서는 실행하지 않는다), 실행하기 전에 필요한 것(Spotify의 세 값을 넣고 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두어 띄운 서버, 허용 목록에 있는 Google 계정, 앱에 등록된 Premium인 Spotify 계정), 실행하는 명령, 종료 코드를 적는다. 실제 값은 적지 않는다.

### 3. 테스트 — `tests/infra/test_spotify_check.py` (새 파일. 길어지면 `test_spotify_check_*.py`로 나눈다)

`unit`이며 네트워크는 이 컴퓨터 안(`127.0.0.1`)만 쓴다. 가짜 백엔드와 대역 서버는 무작위 포트에 띄운다. 가짜 백엔드와 요청을 보내는 도구는 `tests/infra/test_login_check.py`와 같은 방식으로 이 파일에 만든다(그 파일을 고치지 않는다).

- **`FrontendStandIn`의 새 인자**: `page`를 준 대역 서버의 `/`와 `/?spotify=connected`가 그 함수가 돌려준 HTML을 내주고, 함수가 받은 값이 요청의 경로와 쿼리다. `page`를 주지 않은 대역 서버의 `/`는 지금의 로그인 점검의 화면이다(`Google로 로그인`, `내 정보 확인`, `로그아웃`이 있다). `page`를 주어도 `/api` 요청은 화면이 아니라 백엔드로 간다.
- **TC-6.9.1**: `make_stand_in(..., listen_port=0)`으로 만든 대역 서버를 가짜 백엔드 앞에 띄운다. 가짜 백엔드는 `302`, `Location`, `Set-Cookie` 둘로 답한다.
  - `/`는 점검 화면이다(아래 "화면"의 단언). 이 요청은 가짜 백엔드에 닿지 않는다.
  - `POST /api/spotify/token`(본문과 `Cookie`, `Origin` 헤더를 붙인다)과 `GET /api/spotify/callback?code=x&state=y`(`Cookie`를 붙인다)가 메서드, 경로와 쿼리, `Cookie`, `Origin`, 본문 그대로 가짜 백엔드에 닿는다.
  - 응답의 상태 코드, `Location`, **`Set-Cookie` 둘**(각 값이 가짜 백엔드가 보낸 것과 같다)이 그대로 돌아온다. 대역 서버가 `302`를 따라가지 않았다(가짜 백엔드가 받은 요청의 수가 보낸 요청의 수와 같다).
  - `scripts/spotify_check.py`를 AST로 읽어, `scripts.login_check`에서 `FrontendStandIn`을 import하고 `http.server`, `http.client`, `socketserver`, `urllib.request`, `httpx`를 import하지 않으며 `BaseHTTPRequestHandler`를 물려받는 클래스가 없음을 본다.
  - `app`의 모듈, `webbrowser`, `playwright`를 import하지 않는다. `scripts/check.sh`와 `.github/workflows/`의 파일에 `spotify_check`라는 말이 없다.
- **TC-6.9.2**
  - `spotify_check_settings`에 `FRONTEND_URL`을 `http://localhost:5173`, `http://127.0.0.1:5173`, `https://127.0.0.1:5173`으로 넘긴다. 첫째와 셋째는 `ValueError`이고 문구에 `http://127.0.0.1:5173`이 있다. 둘째는 통과하고 `frontend_url`이 그 값이다. `FRONTEND_URL`이 없을 때(기본값 `http://localhost:5173`)도 `ValueError`다.
  - `main`: 설정은 임시 폴더의 `.env.local`에서 읽게 하고 환경변수를 지운다(`tests/infra/test_login_check_main.py`의 방법. **개발자의 `.env.local`을 읽지 않게 한다**). `FRONTEND_URL=http://localhost:5173`이면 `3`으로 끝나고, 표준 오류에 `127.0.0.1`로 바꾸는 방법이 있으며, **대역 서버가 만들어지지 않았다**(대역 서버를 만드는 자리를 불리면 실패하는 가짜로 바꿔 둔다).
  - 출력: 가짜 백엔드가 `POST /api/spotify/token`에 `200`과 `{"access_token": "<테스트가 정한 값>", "expires_at": "2026-12-08T08:28:07Z"}`, `Set-Cookie` 둘(`diegesis_session=<값>`, `diegesis_spotify_state=<값>`)을, `POST /api/spotify/connect`에 `{"authorization_url": "...state=<값>"}`을 응답하게 한다. 대역 서버를 거쳐 두 요청과 `Cookie`를 붙인 `/api/spotify/callback?code=<값>&state=<값>`을 보내고, `report`가 받은 줄을 모두 모은다. **모은 줄과 `/`의 HTML 어디에도 가짜 백엔드가 준 `access_token`, 쿠키의 값, `state`, 요청에 붙인 `code`와 `Cookie`의 값이 없다.** 줄에는 `200`과 `2026-12-08T08:28:07Z`가 있다.
  - 가짜 백엔드가 `POST /api/spotify/token`에 `404`와 `{"code": "SPOTIFY_NOT_CONNECTED", "message": "...", "detail": null}`을, `DELETE /api/spotify/connection`에 `204`를 응답하게 하면, 줄에 `404`와 `SPOTIFY_NOT_CONNECTED`, `204`가 있다.
- **화면** (`check_page`)
  - `/api/auth/google/login`, `/api/spotify/connect`, `/api/spotify/token`, `/api/spotify/connection`, `https://sdk.scdn.co/spotify-player.js`, `https://api.spotify.com/v1/me/player/play`, `spotify:track:`, `position_ms`가 있다.
  - `designated_tracks()`의 곡마다 그 Spotify 트랙 ID와 제목이 있다. 기대값은 `scripts.make_sample_bundles`에서 읽어 만든다(테스트에 ID를 적지 않는다). `designated_tracks()`가 두 곡이고 제목이 `Gymnopédies: No. 1`, `Clair de lune`의 순서이며, `Arirang`이 없다. ID는 `^[0-9A-Za-z]{22}$`에 맞는다.
  - `check_page("/?spotify=connected")`, `denied`, `not_registered`, `failed`의 네 결과에서 `id`가 `spotify-result`인 요소의 글자가 각각 그 값이다(HTML을 `html.parser`로 읽어 그 요소의 글자를 견준다. HTML 전체에 그 낱말이 있는지로 보지 않는다. 안내문에 같은 낱말이 있을 수 있다). `check_page("/")`의 그 요소에는 네 값이 없다.
  - 연결을 시작하는 버튼, 토큰을 받는 버튼, 연결을 끊는 버튼이 HTML에 `disabled` 없이 있다. `check_page("/?spotify=denied")`와 `check_page("/")`의 버튼이 같다(돌아온 값에 따라 버튼이 사라지지 않는다).
  - 화면의 스크립트가 오류 응답의 본문에서 `code`를 읽는다(HTML에 `.code`를 읽는 자리가 있다).
  - `check_page('/?spotify="><script>alert(1)</script>')`의 결과에 `<script>alert(1)</script>`가 그대로 들어 있지 않다.
  - HTML에 `localStorage`, `sessionStorage`, `console.`, `document.cookie`, `iframe`, `open.spotify.com/embed`가 없다.
- 테스트는 실제 서버, compose, Spotify, Google에 요청하지 않는다. 고정 포트(5173, 8080)로 띄우지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_spotify_check*.py -v
uv run pytest tests/infra/test_login_check.py tests/infra/test_login_check_main.py tests/infra/test_login_check_run.py tests/infra/test_login_check_prod.py -v
git diff --exit-code "$(git merge-base main HEAD)" -- 'tests/infra/test_login_check*.py'   # 로그인 점검의 테스트가 그대로다
git log --oneline | grep "test(6-position): RED — Spotify 점검 스크립트의 대역 화면과 주소 검사"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `Set-Cookie` 둘을 쉼표로 이어 하나로 합치거나 마지막 하나만 돌려줘도 초록이면 TC-6.9.1이 틀렸다.
- 대역 서버가 `302`를 따라가도, `POST`의 본문이나 `Origin`이나 `Cookie`나 콜백의 쿼리를 버려도 초록이면 TC-6.9.1이 틀렸다.
- `scripts/spotify_check.py`가 `/api`를 넘기는 처리기를 스스로 한 벌 더 만들어도 초록이면 TC-6.9.1이 틀렸다("넘기는 코드를 한 번 더 만들면 실패해야 합니다").
- 대역 서버의 `/`가 로그인 점검의 화면(세 버튼)이어도 초록이면 TC-6.9.1이 틀렸다. 거꾸로 `page`를 주지 않은 대역 서버의 화면이 달라져도 초록이면 새 인자의 테스트가 틀렸다(로그인 점검의 테스트가 함께 잡는다).
- `http://localhost:5173`으로 대역 서버를 띄워도, 멈추기만 하고 `127.0.0.1`로 바꾸는 방법을 알리지 않아도, `http://127.0.0.1:5173`을 거부해도 초록이면 TC-6.9.2가 틀렸다.
- `exchange_line`이 `Exchange.body`나 `Exchange`의 `repr`을 찍어 `access_token`이 터미널에 나와도, 화면이 토큰을 글자로 보여 줘도 초록이면 TC-6.9.2가 틀렸다(가짜 백엔드가 준 값이 출력과 HTML에 없는지를 본다. 그 값은 다른 글자와 헷갈리지 않는 고유한 값으로 둔다).
- 토큰의 만료 시각과 상태 코드도 찍지 않아 아무것도 보여 주지 않는 구현이 초록이면 TC-6.9.2가 틀렸다.
- 화면이 `/?spotify=denied`로 돌아왔는데 `spotify`의 값을 보여 주지 않거나 언제나 `connected`를 보여 줘도, 연결을 끊은 뒤나 돌아온 뒤에 연결을 시작하는 버튼이 없어져도 초록이면 화면의 테스트가 틀렸다(사람이 MANUAL 점검의 순서 9를 할 수 없다).
- `404`의 줄에 `SPOTIFY_NOT_CONNECTED`가 없어도 초록이면 출력의 테스트가 틀렸다.
- Spotify 트랙 ID를 스크립트나 테스트에 리터럴로 적어, `scripts/make_sample_bundles.py`의 값을 바꿔도 화면이 옛 값을 재생하는데 초록이면 틀렸다(테스트에서 `MENTIONED_TRACKS`를 다른 값으로 바꿔 끼우면 화면의 ID가 따라 바뀌어야 한다).
- ID가 없는 `Arirang`을 재생할 곡에 넣어도 초록이면 틀렸다.
- 재생을 Embed나 미리듣기로 해도, 재생 요청에 `position_ms`나 `device_id`가 없어도 초록이면 화면의 테스트가 틀렸다.
- 로그인 점검의 테스트를 고쳐서 통과시켜도 초록이면 이 step은 끝난 것이 아니다(`git diff --exit-code`가 잡는다).

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? (스크립트가 `app/`을 import하지 않는가)
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가? (의존성을 새로 들이지 않았는가)
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (실행하는 명령 `uv run python scripts/spotify_check.py`와 종료 코드, 스크립트의 함수 이름, `FrontendStandIn`에 더한 `page` 인자, 재생할 곡을 `scripts/make_sample_bundles.py`의 어느 값에서 읽는지, 화면의 버튼 순서, 새 테스트 파일의 이름을 적는다. 화면이나 출력이 `phases/6-position/MANUAL.md`의 순서와 어긋나는 곳이 있으면 그것도 적는다. 다음 step이 README에 이 명령을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 이 step에서 스크립트의 `main`을 실제 서버를 상대로 실행해 보지 마라. 이유: 실제 Google 계정과 Spotify 계정, 사람의 조작이 필요하다. 그 확인은 사람이 MANUAL 점검(TC-6.9.4)에서 한다.
- `scripts/check.sh`나 CI가 이 스크립트의 `main`을 실행하게 만들지 마라. 이유: 점검 스크립트는 사람이 실행한다(ADR-026).
- `/api` 요청을 넘기는 코드를 한 번 더 만들지 마라. 이유: `scripts/login_check.py`의 대역 서버를 가져다 쓴다(E6 S6.9).
- `tests/infra/test_login_check*.py`를 고치지 마라. `scripts/login_check.py`에서 `page` 인자를 넘기는 것 말고는 고치지 마라. 이유: 로그인 점검의 동작과 테스트는 그대로여야 한다. 그 이상을 고쳐야 한다면 `blocked`로 멈춘다.
- Spotify 트랙 ID를 지어내거나, 스크립트와 테스트와 `index.json`의 summary에 리터럴로 적지 마라. 이유: 값은 사람이 골라 `scripts/make_sample_bundles.py`에 넣은 것 하나뿐이다(D-68).
- 토큰, 쿠키, 인가 코드, `state`의 값을 출력하거나 화면에 보이거나 파일에 남기지 마라. 이유: 터미널과 화면을 본 사람이 사용자의 Spotify 계정에 접근할 수 있게 되면 안 된다(E6 "못 박을 것 (Epic 전역)").
- 브라우저를 열거나 조종하는 코드(`webbrowser`, Playwright)를 쓰지 마라. 이유: 스크립트는 브라우저를 조종하지 않는다(ADR-031).
- `app/`을 import하거나 데이터베이스에 접속하지 마라. 이유: 점검 스크립트는 띄운 서버를 바깥에서 보는 도구다.
- Embed(iframe)나 미리듣기로 재생하지 마라. 이유: 쓰지 않기로 했다(D-72). 재생은 API.md 4.13절의 방법 그대로 한다.
- 의존성을 새로 들이지 마라. 이유: 표준 라이브러리와 `scripts/login_check.py`로 충분하다.
- 테스트에서 고정 포트(5173, 8080)를 쓰거나 개발자의 `.env.local`을 읽지 마라. 이유: 개발자가 띄워 둔 서버와 부딪히고, 사람마다 결과가 달라진다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰, 쿠키의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 이유: 이 레포는 공개다.
- 테스트에서 Spotify, Google, 그 밖의 바깥 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: README는 다음 step이 쓴다.
- `phases/6-position/MANUAL.md`와 `manual.postman_collection.json`을 고치지 마라. 이유: 사람이 쓰는 점검표다. 화면이 점검표의 순서를 볼 수 없게 되어 있으면 화면을 고친다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
