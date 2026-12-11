"""Spotify 연결의 네 경로(docs/API.md 4.13절, E6 S6.8).

연결의 시작, 콜백, 토큰 발급, 연결 끊기에서 무엇을 확인하고 무엇을 저장하거나 지울지는
service(app/spotify/service.py)가 정한다. 경로는 관문을 지난 요청을 service에 넘기고, 돌려받은
결과를 응답의 본문, 리디렉션 주소, 쿠키로 바꾸기만 한다. 이 모듈이 지키는 것은 다음과 같다.

- 라우터의 dependencies에는 require_spotify_configured 하나만 건다. 이 함수는 먼저 사용자
  관문(require_user)을 거치고, 그 뒤에 provider.ensure_configured()로 Spotify의 설정값을 확인한다.
  FastAPI는 경로의 dependencies를 경로 함수의 매개변수보다 먼저 풀므로, 순서는 출처 확인(GET이 아닌
  세 경로, app/core/origin.py) → 관문 → 설정의 확인 → 저장소다. 그래서 쿠키 없는 요청은 설정이
  비어 있어도 401이고, 관문을 지난 요청은 설정이 맞지 않으면 저장소를 부르기 전에 500
  INTERNAL_ERROR다. 문제가 된 설정값의 이름은 어댑터가 로그에 남기며, 값은 남기지 않는다(ADR-073).
  Spotify의 설정은 Spotify의 경로에서만 확인하므로, 설정이 비어도 다른 경로는 그대로 동작한다.
- 사용자의 ID는 require_user로 받는다. 라우터의 dependencies에 건 것과 같은 함수이므로 FastAPI가 한
  요청에서 한 번만 푼다.
- service는 get_spotify_service가 요청마다 만든다. provider와 cipher는 공통 층의
  get_spotify_provider와 get_token_cipher로, 저장소는 같은 폴더의 get_spotify_repository로
  받는다(ADR-033, ADR-075). 어댑터, 위치 알림, 책, 음악, 로그인의 모듈을 import하지 않는다.
  테스트는 app.dependency_overrides로 이 넷 가운데 하나를 바꾼다.
- 콜백은 리디렉션으로만 끝난다. 그래서 쿼리를 경로 함수의 매개변수로 받지 않고
  request.query_params에서 읽는다. 매개변수로 받으면 일어날 수 없는 400이 문서에 실린다(ADR-057).
  쿼리 셋은 문서에 선택인 매개변수로 직접 적는다. Location은 FRONTEND_URL로만 만들고 결과 하나만
  담으며, 요청의 Host나 실패의 원인을 담지 않는다(ADR-074). 어느 결과든 diegesis_spotify_state를
  심을 때와 같은 경로로 지운다.
- 쿠키를 심는 Set-Cookie는 app/core/cookies.py의 set_cookie_header로 만든다. Secure는 FRONTEND_URL의
  스킴으로만 정한다(settings.cookie_secure, ADR-027).
- 토큰 경로는 연결이 없을 때 SPOTIFY_NOT_CONNECTED를 예외로 던지지 않고 응답으로 돌려준다. 요청의
  세션(get_db_session)은 경로 함수가 예외 없이 끝나야 커밋하는데, service가 연결을 지운 뒤 None을
  돌려준 경우에 예외를 던지면 그 삭제가 되돌려지기 때문이다(ADR-073). Spotify와 통신하지 못한
  502는 service가 던지는 그대로 둔다.
- access token과 동의 화면의 주소를 담은 응답에는 Cache-Control: no-store를 붙인다.
- 경로는 커밋하지 않고 세션을 열지 않으며, service가 올린 예외를 잡지 않는다. 콜백에서 저장이
  실패하면 302 failed가 아니라 앱 전체의 처리기가 500 INTERNAL_ERROR로 답한다.
- 로그는 service가 남긴다. 경로는 로그를 남기지 않는다. 인가 코드, state, 쿠키의 값, 토큰, 암호문,
  동의 화면의 주소를 로그에 남기지 않기 위해서다.
- 설정은 요청을 받았을 때 읽는다. 모듈의 import와 create_app()은 설정을 읽지 않는다
  (tests/test_main.py).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response

from app.core.config import get_settings
from app.core.cookies import set_cookie_header
from app.core.errors import BAD_GATEWAY, INTERNAL_ERROR, ErrorKind, raises
from app.core.gate import CurrentUser, require_user
from app.core.ports import SpotifyNotConfiguredError, SpotifyProvider, TokenCipher
from app.core.spotify import get_spotify_provider, get_token_cipher
from app.spotify.repository import SpotifyRepository, get_spotify_repository
from app.spotify.schemas import SpotifyConnectResponse, SpotifyTokenResponse
from app.spotify.service import SpotifyService

# 연결을 시작한 브라우저와 사용자를 콜백에서 확인하는 쿠키(docs/API.md 4.13절). 심고 지울 때 이 세
# 값을 쓴다. 지우는 헤더의 Path는 심을 때와 같아야 한다. 쿠키의 값은 service가 만든다.
SPOTIFY_STATE_COOKIE = "diegesis_spotify_state"
SPOTIFY_STATE_COOKIE_PATH = "/api/spotify"
SPOTIFY_STATE_MAX_AGE_SECONDS = 600

# 토큰을 요청한 사용자에게 연결이 없을 때 응답하는 404(docs/API.md 2.3절). 이 오류를 내는 곳은 토큰
# 경로이며, service는 연결이 없음을 None으로 알리고 이 오류를 던지지 않는다(모듈의 설명).
SPOTIFY_NOT_CONNECTED = ErrorKind(
    404,
    "SPOTIFY_NOT_CONNECTED",
    "Spotify가 연결되어 있지 않습니다.",
    when="Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때",
)


def require_spotify_configured(
    user: Annotated[CurrentUser, Depends(require_user)],
    provider: Annotated[SpotifyProvider, Depends(get_spotify_provider)],
) -> None:
    """관문을 지난 요청에서 Spotify의 설정값을 확인한다. 맞지 않으면 500 INTERNAL_ERROR다.

    user는 쓰지 않지만 매개변수로 받는다. 관문이 설정의 확인보다 먼저 풀리게 하기 위해서다.
    ensure_configured는 Spotify에 요청하지 않는다. 예외는 except 블록 밖에서 던져, 설정의 예외를
    원인으로 잇지 않는다.
    """
    try:
        provider.ensure_configured()
    except SpotifyNotConfiguredError:
        configured = False
    else:
        configured = True
    if not configured:
        raise INTERNAL_ERROR.error()


router = APIRouter(
    prefix="/api/spotify", tags=["spotify"], dependencies=[Depends(require_spotify_configured)]
)


def get_spotify_service(
    provider: Annotated[SpotifyProvider, Depends(get_spotify_provider)],
    cipher: Annotated[TokenCipher, Depends(get_token_cipher)],
    store: Annotated[SpotifyRepository, Depends(get_spotify_repository)],
) -> SpotifyService:
    """요청의 provider, cipher, 저장소로 만든 service. FastAPI 의존성이다."""
    return SpotifyService(provider=provider, cipher=cipher, store=store)


UserDependency = Annotated[CurrentUser, Depends(require_user)]
SpotifyServiceDependency = Annotated[SpotifyService, Depends(get_spotify_service)]

# 동의 화면의 주소와 access token은 브라우저와 중간의 캐시에 남기지 않는다.
NO_STORE = "no-store"


@router.post("/connect")
async def start_connect(
    response: Response, user: UserDependency, service: SpotifyServiceDependency
) -> SpotifyConnectResponse:
    """Spotify의 동의 화면의 주소를 돌려주고, state와 사용자의 ID를 쿠키에 담는다.

    리디렉션이 아니라 200이다. 프론트엔드가 받은 주소로 브라우저를 보낸다. 데이터베이스에 쓰지
    않는다.
    """
    settings = get_settings()
    start = service.start_connect(user.id)
    response.headers.append(
        "set-cookie",
        set_cookie_header(
            SPOTIFY_STATE_COOKIE,
            start.state_cookie,
            path=SPOTIFY_STATE_COOKIE_PATH,
            max_age=SPOTIFY_STATE_MAX_AGE_SECONDS,
            secure=settings.cookie_secure,
        ),
    )
    response.headers["Cache-Control"] = NO_STORE
    return SpotifyConnectResponse(authorization_url=start.authorization_url)


# 콜백이 읽는 쿼리. Spotify가 붙이며, 어느 것이 빠져도 service가 결과를 정한다.
CALLBACK_QUERY_NAMES = ("code", "state", "error")


def _optional_query_parameter(name: str) -> dict[str, object]:
    """OpenAPI 문서에 적는 선택인 쿼리 매개변수 하나."""
    return {"name": name, "in": "query", "required": False, "schema": {"type": "string"}}


@router.get(
    "/callback",
    status_code=302,
    response_class=RedirectResponse,
    openapi_extra={"parameters": [_optional_query_parameter(n) for n in CALLBACK_QUERY_NAMES]},
)
async def finish_connect(
    request: Request, user: UserDependency, service: SpotifyServiceDependency
) -> Response:
    """Spotify가 돌려준 결과를 service에 넘기고, 브라우저를 {FRONTEND_URL}/?spotify={결과}로 보낸다.

    어느 결과든 diegesis_spotify_state를 지운다.
    """
    settings = get_settings()
    query = request.query_params
    outcome = await service.finish_connect(
        user_id=user.id,
        code=query.get("code"),
        state=query.get("state"),
        error=query.get("error"),
        state_cookie=request.cookies.get(SPOTIFY_STATE_COOKIE),
    )
    # RedirectResponse의 기본값은 307이다. 콜백은 302로 보낸다(docs/API.md 4.13절).
    response = RedirectResponse(f"{settings.frontend_url}/?spotify={outcome}", status_code=302)
    # 심을 때와 같은 경로로 지운다. 브라우저는 이름과 경로가 모두 같은 쿠키만 지운다.
    response.headers.append(
        "set-cookie", f"{SPOTIFY_STATE_COOKIE}=; Max-Age=0; Path={SPOTIFY_STATE_COOKIE_PATH}"
    )
    return response


@router.post("/token", response_model=SpotifyTokenResponse)
@raises(SPOTIFY_NOT_CONNECTED, BAD_GATEWAY)
async def issue_token(
    response: Response, user: UserDependency, service: SpotifyServiceDependency
) -> SpotifyTokenResponse | Response:
    """재생에 쓸 access token과 그 만료 시각. 연결이 없으면 404 SPOTIFY_NOT_CONNECTED다.

    404는 던지지 않고 돌려준다. service가 쓸 수 없는 연결을 지운 뒤 None을 돌려주었을 때 그 삭제가
    커밋되게 하기 위해서다(모듈의 설명).
    """
    issued = await service.issue_token(user.id)
    if issued is None:
        return SPOTIFY_NOT_CONNECTED.response()
    response.headers["Cache-Control"] = NO_STORE
    return SpotifyTokenResponse(access_token=issued.access_token, expires_at=issued.expires_at)


@router.delete("/connection", status_code=204)
async def disconnect(user: UserDependency, service: SpotifyServiceDependency) -> Response:
    """그 사용자의 연결을 지운다. 연결이 없어도 204이며, Spotify에 요청하지 않는다."""
    await service.disconnect(user.id)
    return Response(status_code=204)
