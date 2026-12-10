"""Spotify 연결의 시작, 콜백의 판단, 재생용 토큰의 발급, 연결 끊기의 규칙(E6 S6.8 T6.8.2).

콜백과 토큰 발급의 순서는 docs/API.md 4.13절의 두 동작 순서이며, 순서가 곧 규칙이다. 저장하는 것과
저장하지 않는 것, 끊어진 연결과 동시 요청을 다루는 방법은 ADR-073에, `state`를 만들고 견주는
방법은 ADR-027에, 이 모듈이 서비스마다 따로 있는 이유는 ADR-075에 있다. 이 모듈이 지키는 것은
다음과 같다.

- HTTP(경로, 쿠키 헤더, 리디렉션 주소, 상태 코드)는 라우터가 맡는다. service는 무엇을 확인하고
  무엇을 쓰고 어떤 결과인지만 정한다. 그래서 app/core/만 import하며, FastAPI, SQLAlchemy, httpx,
  암호화 도구, 어댑터, 이 폴더의 저장소와 모델을 import하지 않는다. Spotify, 암호화, 저장은 세
  포트(SpotifyProvider, TokenCipher, SpotifyConnectionStore)를 거친다(docs/ARCHITECTURE.md 8절).
  위치 알림과 선곡 기록을 읽지 않는다(ADR-075).
- `state`는 security.new_token()으로 만들고 security.secure_equals로 견준다. 이름을 가져오지 않고
  모듈을 거쳐 부르는 이유는 new_token의 독스트링에 있다(ADR-027).
- 콜백은 Spotify에 요청하기 전에 error, 쿠키, `state`, 쿠키의 사용자, code를 이 순서로 본다.
  access_denied는 다른 것을 보기 전에 denied다. failed로 바꾸는 것은 SpotifyProvider가 던진
  SpotifyError와 SpotifyGrantRevokedError뿐이며, 설정의 예외, TokenCipher의 예외, 저장소의
  예외(데이터베이스의 실패)는 잡지 않고 올린다. 공통 에러 처리가 500으로 응답한다.
- 저장하는 것은 암호화한 refresh token과 Spotify가 준 권한뿐이다. access token과 평문의 refresh
  token을 저장소에 넘기지 않는다. 연결을 저장하지 못한 결과(denied, not_registered, failed)에서는
  그 사용자에게 전에 저장한 연결을 지우거나 바꾸지 않는다.
- 토큰 발급이 연결을 지우는 두 경우(Spotify가 그 연결을 더는 받지 않음, 복호화할 수 없음)는
  예외가 아니라 None으로 알린다. 요청의 트랜잭션(get_db_session)은 경로가 예외로 끝나면 되돌리므로,
  예외를 던지면 방금 한 삭제가 남지 않는다. 경로가 None을 받아 404 SPOTIFY_NOT_CONNECTED를 응답으로
  돌려주고, 그때 삭제가 커밋된다(ADR-073). Spotify의 그 밖의 실패는 쓴 것이 없으므로 BAD_GATEWAY를
  예외로 던진다.
- 커밋하지도 트랜잭션을 열지도 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다. 설정을
  읽지 않으며, 설정이 맞는지는 경로의 의존성이 provider.ensure_configured()로 확인한다.
- 상태를 담아 두지 않는다. 연결은 부를 때마다 저장소에서 읽고, access token은 부를 때마다
  Spotify에서 새로 받는다.
- 로그에는 실패의 종류(어느 단계에서 왜)와 사용자의 ID만 남긴다. code, state, 쿠키의 값, 주소,
  access token, refresh token, 암호문, 포트의 예외의 문구를 남기지 않으며, 포트의 예외는 타입의
  이름까지만 남긴다(E6 "못 박을 것").
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from app.core import security
from app.core.errors import BAD_GATEWAY, ErrorKind
from app.core.ports import (
    SpotifyAccessToken,
    SpotifyConnectionStore,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyProvider,
    TokenCipher,
    TokenDecryptError,
)

logger = logging.getLogger(__name__)

# 연결을 시작한 브라우저와 사용자를 콜백에서 확인하는 쿠키(docs/API.md 4.13절). 경로가 심고 지울 때
# 이 세 값을 쓴다. 지우는 헤더의 Path는 심을 때와 같아야 한다.
SPOTIFY_STATE_COOKIE = "diegesis_spotify_state"
SPOTIFY_STATE_COOKIE_PATH = "/api/spotify"
SPOTIFY_STATE_MAX_AGE_SECONDS = 600

# 토큰을 요청한 사용자에게 연결이 없을 때 경로가 응답하는 404(docs/API.md 2.3절). 이 오류를 내는
# 경로가 raises로 적는다. service는 이 오류를 던지지 않는다(모듈 독스트링의 "토큰 발급").
SPOTIFY_NOT_CONNECTED = ErrorKind(
    404,
    "SPOTIFY_NOT_CONNECTED",
    "Spotify가 연결되어 있지 않습니다.",
    when="Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때",
)

# diegesis_spotify_state 쿠키는 "{state}.{user_id}"다. state는 base64url 문자만 쓰고 UUID의 표준
# 표기에는 `.`이 없으므로 `.`으로 나눌 수 있다(docs/API.md 4.13절).
STATE_COOKIE_SEPARATOR = "."

# Spotify가 사용자가 동의 화면에서 취소했을 때 돌려주는 error 쿼리의 값.
ACCESS_DENIED = "access_denied"

# 콜백에서 failed로 바꾸는 SpotifyProvider의 예외. 그 밖의 예외는 잡지 않는다.
_PROVIDER_FAILURES = (SpotifyError, SpotifyGrantRevokedError)


@dataclass(frozen=True)
class ConnectStart:
    """연결을 시작한 결과. 둘 다 state를 담으므로 repr에 드러나지 않는다."""

    authorization_url: str = field(repr=False)
    state_cookie: str = field(repr=False)  # "{state}.{user_id}"


CallbackOutcome = Literal["connected", "denied", "not_registered", "failed"]


@dataclass(frozen=True)
class IssuedToken:
    """재생에 쓸 access token과 그 만료 시각. 토큰은 repr에 드러나지 않는다."""

    access_token: str = field(repr=False)
    expires_at: datetime  # 시간대가 UTC인 시각


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SpotifyService:
    def __init__(
        self,
        *,
        provider: SpotifyProvider,
        cipher: TokenCipher,
        store: SpotifyConnectionStore,
        now: Callable[[], datetime] = _utc_now,  # 시간대가 UTC인 지금 시각
    ) -> None:
        self._provider = provider
        self._cipher = cipher
        self._store = store
        self._now = now

    def start_connect(self, user_id: UUID) -> ConnectStart:
        """state를 하나 만들고 동의 화면의 주소와 state 쿠키의 값을 돌려준다.

        주소는 provider가 준 것을 고치지 않는다. 저장소와 TokenCipher를 부르지 않으므로
        데이터베이스에 쓰지 않는다.
        """
        state = security.new_token()
        authorization_url = self._provider.authorization_url(state=state)
        return ConnectStart(
            authorization_url=authorization_url,
            state_cookie=STATE_COOKIE_SEPARATOR.join((state, str(user_id))),
        )

    async def finish_connect(
        self,
        *,
        user_id: UUID,  # 관문을 통과한, 지금 로그인한 사용자
        code: str | None,  # 쿼리의 code
        state: str | None,  # 쿼리의 state
        error: str | None,  # 쿼리의 error
        state_cookie: str | None,  # diegesis_spotify_state 쿠키
    ) -> CallbackOutcome:
        """docs/API.md 4.13절의 콜백 동작 순서대로 판단하고, 맞으면 연결을 저장한다."""
        if error == ACCESS_DENIED:
            # 다른 것을 보기 전에 본다. 쿠키가 없거나 state가 달라도 취소다.
            logger.info("Spotify 연결 취소: 사용자가 동의 화면에서 취소함 (user_id=%s)", user_id)
            return "denied"
        code = self._checked_code(
            user_id=user_id, code=code, state=state, error=error, state_cookie=state_cookie
        )
        if code is None:
            return "failed"

        try:
            tokens = await self._provider.exchange_code(code)
        except _PROVIDER_FAILURES as exc:
            logger.warning(
                "Spotify 연결 실패: 인가 코드를 토큰으로 바꾸지 못함 (user_id=%s, %s)",
                user_id,
                type(exc).__name__,
            )
            return "failed"
        try:
            registered = await self._provider.is_registered(tokens.access_token)
        except _PROVIDER_FAILURES as exc:
            logger.warning(
                "Spotify 연결 실패: 앱에 등록된 계정인지 확인하지 못함 (user_id=%s, %s)",
                user_id,
                type(exc).__name__,
            )
            return "failed"
        if not registered:
            logger.warning(
                "Spotify 연결 거부: 앱에 등록되지 않은 Spotify 계정이라 저장하지 않음 (user_id=%s)",
                user_id,
            )
            return "not_registered"

        # 저장하는 것은 암호문과 Spotify가 준 권한뿐이다. 연결이 이미 있어도 새 값으로 바꾼다.
        refresh_token_encrypted = self._cipher.encrypt(tokens.refresh_token)
        await self._store.upsert_connection(
            user_id, refresh_token_encrypted=refresh_token_encrypted, scope=tokens.scope
        )
        logger.info("Spotify 연결: 연결을 저장함 (user_id=%s)", user_id)
        return "connected"

    async def issue_token(self, user_id: UUID) -> IssuedToken | None:
        """docs/API.md 4.13절의 토큰 경로 동작 순서대로 access token을 새로 받아 돌려준다.

        None은 "연결이 없다"는 뜻이다. 원래 없었던 경우와, Spotify가 그 연결을 더는 받지 않거나
        저장된 값을 복호화할 수 없어서 이 요청에서 지운 경우가 모두 None이다. Spotify의 그 밖의
        실패는 BAD_GATEWAY를 던지며 연결을 지우거나 바꾸지 않는다.
        """
        # 잠그고 읽는다. 겹친 요청은 앞의 요청이 끝난 뒤에 저장된 값을 읽는다(ADR-073).
        connection = await self._store.lock_connection(user_id)
        if connection is None:
            return None
        try:
            refresh_token = self._cipher.decrypt(connection.refresh_token_encrypted)
        except TokenDecryptError:
            await self._store.delete_connection(user_id)
            logger.warning(
                "Spotify 연결을 지움: 저장된 refresh token을 복호화하지 못함 (user_id=%s)", user_id
            )
            return None

        access = await self._refreshed_access(user_id, refresh_token)
        if access is None:
            await self._store.delete_connection(user_id)
            logger.warning(
                "Spotify 연결을 지움: Spotify가 그 연결을 더는 받지 않음 (user_id=%s)", user_id
            )
            return None
        # 만료 시각은 Spotify의 응답을 받은 뒤의 시각에서 센다.
        received_at = self._now()
        if access.refresh_token is not None:
            # 새 refresh token이 왔으면 암호화해서 저장한 뒤에 돌려준다. 옛 값은 더는 쓸 수 없다.
            await self._store.update_refresh_token(
                user_id, self._cipher.encrypt(access.refresh_token)
            )
        return IssuedToken(
            access_token=access.access_token,
            expires_at=received_at + timedelta(seconds=access.expires_in_seconds),
        )

    async def disconnect(self, user_id: UUID) -> None:
        """그 사용자의 연결을 지운다. 연결이 없어도 오류 없이 끝난다. Spotify에 요청하지 않는다."""
        await self._store.delete_connection(user_id)
        logger.info("Spotify 연결을 끊음 (user_id=%s)", user_id)

    def _checked_code(
        self,
        *,
        user_id: UUID,
        code: str | None,
        state: str | None,
        error: str | None,
        state_cookie: str | None,
    ) -> str | None:
        """Spotify에 요청하기 전에 보는 것을 순서대로 보고, 모두 맞으면 code를 돌려준다.

        하나라도 맞지 않으면 원인을 로그에 남기고 None을 돌려준다. 포트를 부르지 않는다.
        """
        if error is not None:
            logger.warning("Spotify 연결 실패: Spotify가 error 쿼리를 돌려줌 (user_id=%s)", user_id)
            return None
        if state_cookie is None:
            logger.warning("Spotify 연결 실패: state 쿠키가 없음 (user_id=%s)", user_id)
            return None
        parts = state_cookie.split(STATE_COOKIE_SEPARATOR)
        if len(parts) != 2:
            logger.warning("Spotify 연결 실패: state 쿠키가 두 부분이 아님 (user_id=%s)", user_id)
            return None
        cookie_state, cookie_user = parts
        # secure_equals는 어느 한쪽이 비어 있으면 False다. 빈 state끼리 같다고 보지 않는다(ADR-027).
        if not security.secure_equals(cookie_state, state or ""):
            logger.warning("Spotify 연결 실패: state가 맞지 않음 (user_id=%s)", user_id)
            return None
        if cookie_user != str(user_id):
            logger.warning(
                "Spotify 연결 실패: state 쿠키의 사용자가 지금 로그인한 사용자와 다름 (user_id=%s)",
                user_id,
            )
            return None
        if not code:
            logger.warning("Spotify 연결 실패: code가 없음 (user_id=%s)", user_id)
            return None
        return code

    async def _refreshed_access(
        self, user_id: UUID, refresh_token: str
    ) -> SpotifyAccessToken | None:
        """평문의 refresh token으로 access token을 받는다.

        Spotify가 그 연결을 더는 받지 않으면 None이다. 그 밖의 실패는 BAD_GATEWAY를 던진다. 포트의
        예외를 원인으로 잇지 않도록 except 블록 밖에서 던진다.
        """
        try:
            return await self._provider.refresh_access_token(refresh_token)
        except SpotifyGrantRevokedError:
            return None
        except SpotifyError as exc:
            failure = type(exc).__name__
        logger.warning(
            "Spotify 토큰 발급 실패: Spotify와 통신하지 못함 (user_id=%s, %s)", user_id, failure
        )
        raise BAD_GATEWAY.error()
