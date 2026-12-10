"""Spotify 연결 점검 스크립트.

백엔드 담당자가 프론트엔드 레포 없이, 로컬에서 실제 Spotify 계정으로 Spotify 연결과 지정 곡의
재생을 끝까지 확인하는 도구다(docs/backlog/epic-6/E6-position.md의 S6.9, testcase.md의 TC-6.9.4).
프론트엔드를 대신하는 대역 서버가 `FRONTEND_URL`의 주소에 떠서 `/api` 요청을 백엔드로 넘기고,
그 밖의 경로에는 점검 화면을 낸다. 사람은 그 화면에서 위에서부터 차례로 버튼을 누른다.

1. Google로 로그인한다(docs/API.md 4.2절).
2. Spotify를 연결한다. 받은 동의 화면의 주소로 화면을 옮긴다(API.md 4.13절).
3. 토큰을 받는다. 상태 코드와 만료 시각을 본다.
4. Web Playback SDK로 재생 기기를 만든다.
5. 예시 책 묶음에 넣은 Spotify 트랙 ID의 곡(지정 곡)을 재생한다. 재생은 API.md 4.13절의
   "프론트엔드가 지정 곡을 재생하는 방법" 그대로 한다.
6. 연결을 끊고, 토큰을 다시 받아 `404 SPOTIFY_NOT_CONNECTED`를 본다.
7. 연결을 다시 시작해 Spotify의 동의 화면에서 취소하고, `/?spotify=denied`로 돌아오는 것을 본다.

## 누가 언제 실행하는가

사람이 phase의 MANUAL 점검(TC-6.9.4)에서 실행한다. 실제 Google 계정, 실제 Spotify 계정, 사람의
조작이 필요하므로 `scripts/check.sh`와 CI에서는 실행하지 않는다(ADR-026). 검사가 확인하는 것은
Spotify 없이 볼 수 있는 부분(대역 서버가 요청을 넘기는 방식, 주소의 검사, 출력과 화면에 값이 남지
않는 것)뿐이며, 그 테스트는 `tests/infra/test_spotify_check*.py`에 있다.

## 실행하기 전에 필요한 것

- 이 체크아웃(worktree)의 최상위 폴더의 `.env.local`에 Spotify의 세 값(`SPOTIFY_CLIENT_ID`,
  `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`)과 Google의 두 값을 넣고, `FRONTEND_URL`을
  `http://127.0.0.1:5173`으로 둔다. 그 파일로 서버를 띄워 둔다
  (`docker compose --env-file .env.local up --build -d --wait`). 값을 정하는 방법은
  docs/CONFIGURATION.md 3.7절에 있다.
- Spotify 개발자 대시보드와 Google 콘솔에 `http://127.0.0.1:5173`의 돌아올 주소를 등록해 둔다
  (docs/INFRA.md 3.10절).
- 허용 목록에 넣은 Google 계정과, Spotify 앱에 등록된 Premium인 Spotify 계정.

## 실행하는 명령

    uv run python scripts/spotify_check.py

인자는 없다. 로컬 전용이며 운영 모드는 없다. `uv run python -m scripts.spotify_check`로도 실행된다.
브라우저에서 `http://127.0.0.1:5173/`을 열고(`localhost`로 열지 않는다), 끝내려면 Ctrl+C를 누른다.

`FRONTEND_URL`, `API_PORT`, `DB_PORT`는 로그인 점검(`scripts/login_check.py`)과 같은 방법으로
정한다. 환경변수가 있으면 그것을, 없으면 이 체크아웃의 최상위 폴더의 `.env.local`을, 그것도 없으면
compose의 기본값을 쓴다. 그런 다음 `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 대역
서버를 띄우지 않고 멈춘다. Spotify는 돌아올 주소의 호스트로 `localhost`를 받지 않기
때문이다(ADR-074).

## 종료 코드

- 0: 사람이 Ctrl+C를 눌러 대역 서버를 내렸다. 점검의 결과는 사람이 화면과 터미널을 보고 판정한다.
- 2: 명령의 인자가 잘못됐다(이 스크립트는 인자를 받지 않는다).
- 3: 대역 서버를 띄우기 전에 멈췄다. 설정을 읽지 못했거나, `FRONTEND_URL`이 `http://127.0.0.1:포트`의
  꼴이 아니거나, 그 포트를 이미 무엇인가가 쓰고 있다. 고치는 방법을 표준 오류에 찍는다.

## 지키는 것

- `/api` 요청을 백엔드로 넘기는 코드는 `scripts/login_check.py`의 대역 서버(`FrontendStandIn`)
  하나만 쓴다. 이 파일은 화면(`check_page`)과 터미널의 줄(`exchange_line`)만 바꿔 넣는다(E6 S6.9).
- 브라우저를 열거나 조종하지 않고, 비밀번호나 토큰을 입력받지 않는다(ADR-031).
- `app/`을 import하지 않고 데이터베이스에 접속하지 않는다. 띄운 서버를 바깥에서 보는 도구다.
  `spotify_connections`의 행은 사람이 SQL로 본다.
- 토큰, 쿠키, 인가 코드, `state`의 값을 출력하거나 화면에 보이거나 파일에 남기지 않는다. 파일을 쓰지
  않는다. 터미널에는 요청마다 메서드, 경로, 상태 코드와, 토큰 응답의 만료 시각이나 오류 응답의
  `code`만 찍는다. 화면도 access token을 스크립트의 변수에만 두고 글자, 저장소, 주소에 넣지 않는다.
- `.env.local`의 `SPOTIFY_`로 시작하는 값을 읽어 쓰거나 출력하지 않는다. 그 값은 서버가 쓴다.
- 재생할 곡은 `scripts/make_sample_bundles.py`의 `MENTIONED_TRACKS`에서 Spotify 트랙 ID가 있는
  곡을 읽는다. Spotify 트랙 ID를 이 파일에 다시 적지 않는다. 사람이 고른 값을 두 곳에 적으면 한쪽만
  바뀔 수 있다(D-68).
"""

import argparse
import html
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

# `python scripts/spotify_check.py`로 실행하면 sys.path의 맨 앞이 scripts/ 폴더가 되어, 레포
# 최상위의 scripts 패키지(로그인 점검과 예시 책 묶음의 스크립트)를 찾지 못한다. 그때에만 레포
# 최상위를 더한다.
# `python -m`으로 실행하거나 테스트에서 import하면 __package__가 "scripts"이므로 더하지 않는다.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import make_sample_bundles
from scripts.login_check import (
    COMPOSE_UP,
    DOTENV_PATH,
    EXIT_OK,
    EXIT_PREFLIGHT,
    LOGIN_PATH,
    CheckSettings,
    Exchange,
    FrontendStandIn,
    parse_dotenv,
    port_in_use,
    resolve_settings,
)

# Spotify는 돌아올 주소의 호스트로 localhost를 받지 않고 루프백 주소는 이 꼴만 받는다(ADR-074).
LOOPBACK_IP = "127.0.0.1"
SPOTIFY_FRONTEND_URL = f"http://{LOOPBACK_IP}:5173"

# 화면이 부르는 경로. docs/API.md 4.13절의 엔드포인트다.
CONNECT_PATH = "/api/spotify/connect"
TOKEN_PATH = "/api/spotify/token"
CONNECTION_PATH = "/api/spotify/connection"
# 화면이 재생하는 방법. API.md 4.13절의 "프론트엔드가 지정 곡을 재생하는 방법"이다.
SDK_URL = "https://sdk.scdn.co/spotify-player.js"
PLAY_URL = "https://api.spotify.com/v1/me/player/play"

# 콜백이 프론트엔드로 돌려보낼 때 붙이는 쿼리(`/?spotify=connected` 등)와 그 값을 보여 주는 요소.
RESULT_QUERY = "spotify"
RESULT_ELEMENT_ID = "spotify-result"
NO_RESULT = "없음"

# 사람이 Ctrl+C를 누를 때까지 기다리는 동안 깨어나는 간격.
WAIT_POLL_SECONDS = 1.0

FRONTEND_FIX = (
    f"Spotify 점검의 FRONTEND_URL은 http://{LOOPBACK_IP}:포트 꼴이어야 한다. Spotify는 돌아올 "
    "주소의 호스트로 localhost를 받지 않는다(ADR-074). 고치는 방법: 이 체크아웃의 최상위 폴더의 "
    f".env.local에 FRONTEND_URL={SPOTIFY_FRONTEND_URL}을 두고 서버를 다시 띄운다({COMPOSE_UP}). "
    f"브라우저도 {SPOTIFY_FRONTEND_URL}으로 연다."
)


# --- 재생할 곡 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class DesignatedTrack:
    """화면이 재생하는 지정 곡 하나. 값은 예시 책 묶음의 언급된 곡에서 읽는다."""

    title: str
    artist: str | None
    spotify_track_id: str


def designated_tracks() -> tuple[DesignatedTrack, ...]:
    """예시 책 묶음의 언급된 곡 가운데 Spotify 트랙 ID가 있는 곡을 적힌 순서대로 돌려준다.

    부를 때마다 `scripts/make_sample_bundles.py`의 `MENTIONED_TRACKS`를 읽는다. 같은 ID가 여러
    장면에 있으면 처음 것 하나만 둔다.
    """
    tracks: list[DesignatedTrack] = []
    seen: set[str] = set()
    for scene in make_sample_bundles.MENTIONED_TRACKS:
        for track in scene:
            track_id = track.spotify_track_id
            if track_id is None or track_id in seen:
                continue
            seen.add(track_id)
            tracks.append(DesignatedTrack(track.title, track.artist, track_id))
    return tuple(tracks)


# --- 설정 ------------------------------------------------------------------------------------


def spotify_check_settings(environ: Mapping[str, str], dotenv: Mapping[str, str]) -> CheckSettings:
    """로그인 점검과 같은 방법(`resolve_settings`)으로 값을 정한 뒤 `FRONTEND_URL`의 꼴을 본다.

    `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 고치는 방법을 담은 ValueError를 낸다.
    `http://localhost:5173`(compose의 기본값)은 `resolve_settings`를 지나지만 여기서 막는다.
    """
    try:
        settings = resolve_settings(environ, dotenv)
    except ValueError as error:
        if "FRONTEND_URL" in str(error):
            raise ValueError(f"{error}\n{FRONTEND_FIX}") from None
        raise
    parts = urlsplit(settings.frontend_url)
    if (
        parts.hostname != LOOPBACK_IP
        or parts.port is None
        or settings.frontend_url != f"http://{LOOPBACK_IP}:{parts.port}"
    ):
        raise ValueError(
            f"FRONTEND_URL이 http://{LOOPBACK_IP}:포트 꼴이 아니다: {settings.frontend_url!r}\n"
            f"{FRONTEND_FIX}"
        )
    return settings


def _settings() -> CheckSettings:
    """설정을 정한다. 읽지 못하면 OSError나 ValueError를 낸다."""
    dotenv = parse_dotenv(DOTENV_PATH.read_text(encoding="utf-8")) if DOTENV_PATH.exists() else {}
    return spotify_check_settings(os.environ, dotenv)


# --- 화면 ------------------------------------------------------------------------------------

# 점검 화면. 사람이 위에서 아래로 버튼을 누르며, 어느 버튼이든 언제든 몇 번이든 누를 수 있다.
# 버튼을 막아 두지 않는 것은 사람이 토큰을 여러 번 받고, 연결을 끊은 뒤에도 받고, 끊은 뒤에 연결을
# 다시 시작하기 때문이다(TC-6.9.4). `/api`는 프론트엔드처럼 상대 경로로, 쿠키를 붙여 부른다. access
# token은 스크립트의 변수에만 두며, 화면의 글자, 저장소, 주소에 넣지 않는다. 자리표시(`__이름__`)는
# `check_page`가 한 번에 채운다.
_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>Spotify 연결 점검</title>
<style>
body { font-family: sans-serif; max-width: 52rem; margin: 2rem auto; line-height: 1.6; }
code { background: #f2f2f2; padding: 0 0.2em; }
li { margin: 0.4em 0; }
</style>
</head>
<body>
<h1>Spotify 연결 점검</h1>
<p>로컬 Spotify 점검의 화면입니다. 위에서부터 차례로 누릅니다. 어느 버튼이든 언제든, 몇 번이든
누를 수 있습니다. 응답의 상태 코드와 오류의 code는 아래의 "요청과 응답"에 쌓입니다.</p>
<p>지금 주소: <code id="address">__ADDRESS__</code></p>
<p>Spotify에서 돌아온 결과: <strong id="spotify-result">__RESULT__</strong></p>
<ol>
<li><button id="login" type="button">Google로 로그인</button>
허용 목록에 있는 Google 계정으로 로그인합니다.</li>
<li><button id="connect" type="button">Spotify 연결</button>
Spotify의 동의 화면에서 앱을 만든 Premium 계정으로 동의하면, 이 화면이
<code>/?spotify=connected</code>로 다시 열립니다.</li>
<li><button id="token" type="button">토큰 받기</button>
상태: <span id="token-status">아직 받지 않음</span>,
만료 시각(expires_at): <code id="expires-at">-</code>,
받은 때 브라우저의 지금 시각(UTC): <code id="browser-now">-</code></li>
<li><button id="device" type="button">재생 기기 만들기</button>
Web Playback SDK의 재생 기기: <span id="device-status">없음</span></li>
<li>지정 곡 재생(처음부터 재생합니다):
<ul>
__TRACKS__
</ul>
재생 상태: <span id="player-state">-</span></li>
<li><button id="disconnect" type="button">연결 끊기</button>
끊은 뒤에 3번(토큰 받기)을 다시 눌러 <code>404 SPOTIFY_NOT_CONNECTED</code>를 봅니다.</li>
<li>끊은 뒤에 2번(Spotify 연결)을 다시 눌러 Spotify의 동의 화면에서 취소합니다. 이 화면이
<code>/?spotify=denied</code>로 다시 열립니다.</li>
</ol>
<h2>요청과 응답</h2>
<ol id="log"></ol>
<script>
const $ = (id) => document.getElementById(id);
// access token은 이 변수에만 둔다. 화면의 글자, 저장소, 주소에 넣지 않는다.
let accessToken = null;
let player = null;
let deviceId = null;
let sdkLoading = null;

function log(text) {
  const item = document.createElement('li');
  item.textContent = text;
  $("log").appendChild(item);
}

function utcNow() {
  return new Date().toISOString().slice(0, 19) + 'Z';
}

// 오류 응답이면 본문의 code만 읽는다. 본문의 다른 필드와 성공 응답의 본문은 보여 주지 않는다.
async function call(method, path) {
  let response;
  try {
    response = await fetch(path, { method, credentials: 'include' });
  } catch (error) {
    log(`${method} ${path} → 보내지 못함`);
    return null;
  }
  let body = null;
  if (response.status !== 204) {
    try {
      body = await response.json();
    } catch (error) {
      body = null;
    }
  }
  const code = !response.ok && body && typeof body.code === 'string' ? ` ${body.code}` : '';
  log(`${method} ${path} → ${response.status}${code}`);
  return { status: response.status, ok: response.ok, body, code };
}

async function fetchToken() {
  const result = await call('POST', '__TOKEN__');
  $("browser-now").textContent = utcNow();
  if (result === null) {
    $("token-status").textContent = '보내지 못함';
    return null;
  }
  $("token-status").textContent = `${result.status}${result.code}`;
  const body = result.body;
  if (result.ok && body && typeof body.access_token === 'string'
      && typeof body.expires_at === 'string') {
    accessToken = body.access_token;
    $("expires-at").textContent = body.expires_at;
    return accessToken;
  }
  accessToken = null;
  $("expires-at").textContent = '-';
  return null;
}

$("login").onclick = () => {
  window.location.href = '__LOGIN__';
};

$("connect").onclick = async () => {
  const result = await call('POST', '__CONNECT__');
  const body = result && result.body;
  if (result && result.ok && body && typeof body.authorization_url === 'string') {
    // 받은 주소를 고치지 않고 화면을 옮긴다. 주소는 화면에 보여 주지 않는다.
    window.location.href = body.authorization_url;
  }
};

$("token").onclick = () => {
  fetchToken();
};

function loadSdk() {
  if (window.Spotify) {
    return Promise.resolve();
  }
  if (sdkLoading === null) {
    sdkLoading = new Promise((resolve, reject) => {
      window.onSpotifyWebPlaybackSDKReady = () => resolve();
      const script = document.createElement('script');
      script.src = '__SDK_URL__';
      script.onerror = () => {
        sdkLoading = null;
        reject(new Error('sdk'));
      };
      document.body.appendChild(script);
    });
  }
  return sdkLoading;
}

function showDevice(text) {
  $("device-status").textContent = text;
  log(`재생 기기: ${text}`);
}

$("device").onclick = async () => {
  try {
    await loadSdk();
  } catch (error) {
    showDevice('SDK를 불러오지 못함');
    return;
  }
  if (player) {
    player.disconnect();
    deviceId = null;
  }
  player = new Spotify.Player({
    name: 'Diegesis Spotify 점검',
    // SDK는 토큰이 필요할 때마다 이 콜백을 부른다. 그때마다 백엔드에서 새로 받는다.
    getOAuthToken: (callback) => {
      fetchToken().then((token) => {
        if (token) {
          callback(token);
        }
      });
    },
  });
  player.addListener('ready', ({ device_id }) => {
    deviceId = device_id;
    showDevice(`ready (device_id ${device_id})`);
  });
  player.addListener('not_ready', ({ device_id }) => {
    if (deviceId === device_id) {
      deviceId = null;
    }
    showDevice(`not_ready (device_id ${device_id})`);
  });
  // 오류 이벤트는 종류만 보여 준다.
  for (const name of ['initialization_error', 'authentication_error', 'account_error',
                      'playback_error', 'autoplay_failed']) {
    player.addListener(name, () => showDevice(name));
  }
  player.addListener('player_state_changed', (state) => {
    if (!state) {
      $("player-state").textContent = '이 기기에서 재생하고 있지 않음';
      return;
    }
    const track = state.track_window && state.track_window.current_track;
    const title = track ? track.name : '-';
    const paused = state.paused ? '멈춤' : '재생 중';
    $("player-state").textContent = `${title}, ${paused}, 위치 ${state.position}ms`;
  });
  const connected = await player.connect();
  showDevice(connected ? '연결 중(ready를 기다림)' : 'connect 실패');
};

// 재생은 사람이 버튼을 누른 조작에서 시작한다. 브라우저가 조작 없이 시작하는 재생을 막을 수 있다.
async function play(trackId) {
  if (player) {
    player.activateElement();
  }
  if (!deviceId) {
    log('재생: 재생 기기가 없습니다. 4번(재생 기기 만들기)을 먼저 누릅니다.');
    return;
  }
  const token = accessToken || await fetchToken();
  if (!token) {
    log('재생: 토큰이 없습니다. 3번(토큰 받기)의 응답을 봅니다.');
    return;
  }
  let response;
  try {
    response = await fetch(`__PLAY_URL__?device_id=${encodeURIComponent(deviceId)}`, {
      method: 'PUT',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ uris: [`spotify:track:${trackId}`], position_ms: 0 }),
    });
  } catch (error) {
    log(`PUT /v1/me/player/play (${trackId}) → 보내지 못함`);
    return;
  }
  log(`PUT /v1/me/player/play (${trackId}) → ${response.status}`);
}

for (const button of document.querySelectorAll('button[data-track-id]')) {
  button.onclick = () => play(button.dataset.trackId);
}

$("disconnect").onclick = async () => {
  await call('DELETE', '__CONNECTION__');
  // 연결을 끊으면 메모리의 토큰을 버리고 재생을 멈춘다(API.md 4.13절).
  accessToken = null;
  if (player) {
    player.pause().catch(() => {});
  }
};
</script>
</body></html>
"""

_PLACEHOLDER = re.compile(r"__([A-Z]+(?:_[A-Z]+)*)__")


def _track_items(tracks: Sequence[DesignatedTrack]) -> str:
    if not tracks:
        return "<li>예시 책 묶음에 Spotify 트랙 ID가 있는 곡이 없습니다.</li>"
    items: list[str] = []
    for track in tracks:
        label = track.title if track.artist is None else f"{track.title} — {track.artist}"
        track_id = html.escape(track.spotify_track_id)
        items.append(
            f'<li><button type="button" class="play" data-track-id="{track_id}">재생</button> '
            f"{html.escape(label)} (<code>{track_id}</code>)</li>"
        )
    return "\n".join(items)


def _spotify_result(address: str) -> str:
    """주소의 `spotify` 쿼리의 값. 없으면 `없음`이다. 여럿이면 처음 것이다."""
    values = parse_qs(urlsplit(address).query).get(RESULT_QUERY)
    return values[0] if values else NO_RESULT


def check_page(address: str) -> str:
    """대역 서버의 `/`(과 `/api` 밖의 모든 경로)에 뜨는 점검 화면.

    `address`는 요청의 경로와 쿼리다. 주소와 `spotify` 쿼리의 값은 HTML로 이스케이프해서 넣는다.
    자리표시는 한 번에 채운다. 넣은 값에 든 글자가 다른 자리표시로 읽히지 않게 하기 위해서다.
    """
    values = {
        "ADDRESS": html.escape(address),
        "RESULT": html.escape(_spotify_result(address)),
        "TRACKS": _track_items(designated_tracks()),
        "LOGIN": LOGIN_PATH,
        "CONNECT": CONNECT_PATH,
        "TOKEN": TOKEN_PATH,
        "CONNECTION": CONNECTION_PATH,
        "SDK_URL": SDK_URL,
        "PLAY_URL": PLAY_URL,
    }
    return _PLACEHOLDER.sub(lambda match: values[match.group(1)], _PAGE)


# --- 터미널에 찍는 줄 --------------------------------------------------------------------------


def exchange_line(exchange: Exchange) -> str:
    """대역 서버를 지난 요청 하나를 한 줄로 바꾼다.

    담는 것은 메서드, 경로, 상태 코드다. `POST /api/spotify/token`의 200이면 본문의 `expires_at`을,
    오류 응답(4xx, 5xx)이면 본문의 `code`를 더한다. 값이 글자가 아니면 더하지 않는다. 본문의 다른 값
    (access token, 동의 화면의 주소)과 화면의 쿼리(콜백이 돌려보낸 `spotify`의 값)는 담지 않는다.
    """
    path = urlsplit(exchange.target).path or exchange.target
    line = f"{exchange.method} {path} → {exchange.status}"
    body = exchange.body or {}
    if exchange.method == "POST" and path == TOKEN_PATH and exchange.status == 200:
        expires_at = body.get("expires_at")
        if isinstance(expires_at, str):
            line += f" expires_at={expires_at}"
    elif exchange.status >= 400:
        code = body.get("code")
        if isinstance(code, str):
            line += f" {code}"
    return line


def _print_line(line: str) -> None:
    print(line, flush=True)


# --- 대역 서버 -------------------------------------------------------------------------------


def make_stand_in(
    settings: CheckSettings,
    *,
    listen_port: int | None = None,
    report: Callable[[str], None] = _print_line,
) -> FrontendStandIn:
    """로그인 점검의 대역 서버에 점검 화면을 바꿔 넣는다. 띄우지는 않는다.

    `listen_port`가 None이면 `FRONTEND_URL`의 포트에서 받는다. 대역 서버를 지난 요청마다
    `exchange_line`으로 만든 줄을 `report`에 넘긴다. `report`는 대역 서버의 스레드에서 불린다.
    """

    def observe(exchange: Exchange) -> None:
        report(exchange_line(exchange))

    return FrontendStandIn(
        listen_host=settings.frontend_host,
        listen_port=settings.frontend_port if listen_port is None else listen_port,
        backend_url=settings.backend_url,
        observe=observe,
        page=check_page,
    )


def wait_for_interrupt() -> None:
    """사람이 Ctrl+C를 누를 때까지 기다린다. 누르면 KeyboardInterrupt가 올라온다."""
    while True:
        time.sleep(WAIT_POLL_SECONDS)


def _guide(settings: CheckSettings) -> str:
    tracks = ", ".join(
        track.title if track.artist is None else f"{track.title}({track.artist})"
        for track in designated_tracks()
    )
    return "\n".join(
        [
            f"대역 서버가 {settings.frontend_url}에서 받고 있다. "
            f"/api 요청은 백엔드({settings.backend_url})로 넘긴다.",
            "",
            f"브라우저에서 {settings.frontend_url}/ 을 연다. "
            f"localhost가 아니라 {LOOPBACK_IP}로 연다. 쿠키가 호스트마다 따로이고, "
            "Spotify가 localhost를 돌아올 주소로 받지 않기 때문이다.",
            "화면에서 위에서부터 차례로 한다(docs/backlog/epic-6/testcase.md의 TC-6.9.4).",
            "  1. Google로 로그인: 허용 목록에 있는 Google 계정으로 로그인한다.",
            "  2. Spotify 연결: 앱을 만든 Premium 계정으로 동의하면 "
            "/?spotify=connected로 돌아온다.",
            "  3. 토큰 받기: 200과 만료 시각(한 시간쯤 뒤)을 본다.",
            "  4. 재생 기기 만들기: ready와 device_id를 본다.",
            f"  5. 지정 곡 재생: {tracks}을 차례로 재생한 뒤 토큰을 한 번 더 받는다.",
            "  6. 연결 끊기: 204를 본 뒤 토큰 받기를 다시 눌러 404 SPOTIFY_NOT_CONNECTED를 본다.",
            "  7. 연결을 다시 시작해 Spotify의 동의 화면에서 취소하면 /?spotify=denied로 돌아온다.",
            "spotify_connections의 행은 SQL로 본다. 요청마다 아래에 한 줄씩 찍는다. "
            "토큰과 쿠키의 값은 찍지 않는다.",
            "끝내려면 Ctrl+C를 누른다.",
            "",
        ]
    )


# --- main ------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="spotify_check",
        description=(
            "실제 Spotify 계정으로 연결과 재생을 확인하는 로컬 점검의 대역 서버를 띄운다. "
            "인자는 없다."
        ),
    )
    parser.parse_args(argv)

    try:
        settings = _settings()
    except (OSError, ValueError) as error:
        print(f"설정을 읽지 못했다: {error}", file=sys.stderr)
        return EXIT_PREFLIGHT

    if port_in_use(settings.frontend_host, settings.frontend_port):
        print(
            f"{settings.frontend_url}의 포트({settings.frontend_port})를 이미 무엇인가가 "
            "쓰고 있다. 대역 서버가 이 주소에 떠야 하므로, 프론트엔드의 개발 서버가 떠 있으면 "
            "끄고 다시 실행한다.",
            file=sys.stderr,
        )
        return EXIT_PREFLIGHT

    stand_in = make_stand_in(settings)
    try:
        stand_in.start()
    except OSError as error:
        print(
            f"대역 서버를 {settings.frontend_url}에 띄우지 못했다: {type(error).__name__}. "
            "프론트엔드의 개발 서버가 떠 있으면 끄고 다시 실행한다.",
            file=sys.stderr,
        )
        return EXIT_PREFLIGHT
    try:
        print(_guide(settings), flush=True)
        wait_for_interrupt()
    except KeyboardInterrupt:
        pass
    finally:
        stand_in.stop()
    print("\n대역 서버를 내렸다.", flush=True)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
