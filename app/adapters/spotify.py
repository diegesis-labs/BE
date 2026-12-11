"""SpotifyProvider 포트의 Spotify 구현과, 설정에서 Spotify 연결의 두 포트를 만드는 곳.

ADR-028, ADR-073, ADR-074, ADR-075. httpx로 Spotify의 계정 서비스와 Web API에 직접 통신한다.

- 부르는 주소는 아래 상수의 셋뿐이다. 동의 화면의 주소는 만들기만 하고 요청하지 않는다. 세 주소는
  설정값이나 요청에서 받지 않는다. 백엔드는 Spotify의 재생 API와 검색 API를 부르지 않는다(ADR-073).
- 돌아올 주소는 FRONTEND_URL 뒤에 CALLBACK_PATH를 붙인 값이며, 요청의 Host로 만들지 않는다
  (ADR-074). 이 어댑터는 요청을 받지 않는다.
- 토큰을 받는 두 요청은 Client ID와 secret을 Basic 헤더로만 보내고 본문에 담지 않는다. PKCE는 쓰지
  않는다(ADR-073).
- 실패는 포트의 예외로 바꾼다. refresh token으로 토큰을 받다가 200이 아닌 응답의 JSON 본문에서
  error가 정확히 invalid_grant일 때에만 SpotifyGrantRevokedError이고, 그 밖의 실패는 모두
  SpotifyError다. 부르는 쪽이 앞의 예외에서만 저장된 연결을 지우기 때문이다(S6.8).
- 인가 코드, access token, refresh token, client secret, Authorization 헤더의 값, 응답의 본문을
  예외의 문구와 로그에 넣지 않는다. 문구에는 어느 요청이 어느 상태 코드로, 또는 어떤 종류의 예외로
  실패했는지만 적는다. 바깥 라이브러리의 예외는 그 값을 담고 있을 수 있으므로(UnicodeEncodeError의
  repr, 헤더 값을 담은 httpx의 예외), 아래 도우미가 None이나 예외의 종류로 바꾸고 except 블록 밖에서
  포트의 예외를 던진다. 그래야 원래의 예외가 `__cause__`나 `__context__`로 남지 않는다.
- 어댑터의 객체는 앱마다 하나를 요청들이 함께 쓴다(app/core/spotify.py). 그래서 httpx의 클라이언트를
  담아 두지 않고 요청마다 만들어 닫는다. access token과 프로필도 담아 두지 않는다.
- 이름과 기능은 Spotify가 하는 일 그대로다. 다른 서비스를 위한 매개변수나 공통 상위 클래스를 두지
  않는다(ADR-075).

설정에서 두 포트의 구현체를 만드는 곳도 이 파일이다. 세 값(SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET,
SPOTIFY_TOKEN_ENCRYPTION_KEY)을 함께 보고, 하나라도 비어 있거나 암호화 키가 Fernet의 키가 아니면
두 포트 모두 부를 때마다 실패하는 구현체를 돌려준다. 만드는 일은 설정이 어떻든 실패하지 않는다
(ADR-073).
Fernet은 app/adapters/token_cipher.py를 거쳐서만 쓰며, 이 파일은 암호화 도구를 import하지 않는다.
`app/` 안에서 Spotify의 주소가 적힌 파일은 이것 하나다.
"""

import base64
import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from app.adapters.token_cipher import FernetTokenCipher, is_fernet_key
from app.core.config import Settings
from app.core.ports import (
    SpotifyAccessToken,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    SpotifyProvider,
    SpotifyTokens,
    TokenCipher,
)

logger = logging.getLogger(__name__)

# 세 주소는 코드의 상수다. 설정값이나 요청에서 받지 않는다(E6 S6.6 "못 박을 것").
AUTHORIZATION_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"
PROFILE_ENDPOINT = "https://api.spotify.com/v1/me"
CALLBACK_PATH = "/api/spotify/callback"
# 앞의 셋은 Web Playback SDK가 요구하고, 마지막은 재생할 곡을 지정하는 데 필요하다(ADR-073).
SCOPE = "streaming user-read-email user-read-private user-modify-playback-state"
# Spotify가 응답하지 않을 때 요청이 끝없이 붙들려 있지 않도록 연결, 읽기, 쓰기, 연결 풀 대기에 모두
# 이 시간을 건다. Google과 통신할 때와 같다(ADR-073).
REQUEST_TIMEOUT_SECONDS = 10.0

# Spotify가 그 refresh token을 더는 받지 않는다고 알리는 OAuth의 오류 코드(RFC 6749 5.2절).
_REVOKED_GRANT_ERROR = "invalid_grant"

# 받는 가장 긴 유효 시간(초), 1년이다. access token은 한 시간쯤 유효하므로(docs/API.md 4.13절)
# 이보다 긴 값은 해석할 수 없는 응답으로 본다. 상한이 없으면 부르는 쪽이 만료 시각을 계산하다
# 날짜의 범위를 넘어 OverflowError가 난다.
_MAX_EXPIRES_IN_SECONDS = 365 * 24 * 60 * 60

# 데이터베이스가 담을 수 없는 글자. U+0000은 text에 담기지 않고, 짝이 없는 서로게이트는 UTF-8로
# 나타낼 수 없다. 이런 글자가 든 권한은 해석할 수 없는 응답으로 본다. 저장할 때 데이터베이스의
# 오류가 되면 콜백이 failed가 아니라 500이 되기 때문이다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# 설정값의 이름. 문제가 되면 이 순서로 알린다.
_CLIENT_ID = "SPOTIFY_CLIENT_ID"
_CLIENT_SECRET = "SPOTIFY_CLIENT_SECRET"
_ENCRYPTION_KEY = "SPOTIFY_TOKEN_ENCRYPTION_KEY"


# 아래 도우미들은 풀거나 바꾸지 못하면 예외를 내지 않고 None을 돌려준다. 부르는 쪽이 except 블록
# 밖에서 포트의 예외를 내야, 그 값을 담은 원래의 예외가 `__context__`로 남지 않는다.


def _loads_json_object(data: bytes) -> dict[str, Any] | None:
    """UTF-8 JSON 객체로 풀 수 있으면 그 객체를 돌려준다. 배열, 문자열 같은 값도 None이다."""
    try:
        value = json.loads(data.decode("utf-8"))
    except ValueError, RecursionError:
        return None
    return value if isinstance(value, dict) else None


def _basic_authorization(client_id: str, client_secret: str) -> str | None:
    """Client ID와 secret을 `:`로 이어 base64로 적은 Basic 헤더의 값.

    UTF-8로 바꿀 수 없는 값(짝이 없는 서로게이트)이면 None이다.
    """
    try:
        credentials = f"{client_id}:{client_secret}".encode()
    except UnicodeEncodeError:
        return None
    return f"Basic {base64.b64encode(credentials).decode('ascii')}"


def _nonempty_text(value: object) -> str | None:
    """비어 있지 않은 문자열이면 그 값, 아니면 None."""
    return value if isinstance(value, str) and value else None


def _encodable_text(value: object) -> str | None:
    """비어 있지 않고 UTF-8로 바꿀 수 있는 문자열이면 그 값, 아니면 None.

    짝이 없는 서로게이트가 든 문자열은 UTF-8로 바꿀 수 없다. 그런 토큰을 그대로 넘기면 암호화하거나
    헤더와 응답의 본문으로 적을 때 인코딩 오류가 나서, 부르는 쪽이 500이 된다.
    """
    text = _nonempty_text(value)
    if text is None:
        return None
    try:
        text.encode()
    except UnicodeEncodeError:
        return None
    return text


def _storable_text(value: object) -> str | None:
    """비어 있지 않고 데이터베이스가 담을 수 없는 글자가 없는 문자열이면 그 값, 아니면 None."""
    text = _nonempty_text(value)
    if text is None or _UNSTORABLE_CHARACTER.search(text):
        return None
    return text


def _lifetime_seconds(value: object) -> int | None:
    """0보다 크고 1년 이하인 정수이면 그 값, 아니면 None. 불리언은 정수로 보지 않는다."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 < value <= _MAX_EXPIRES_IN_SECONDS else None


class SpotifyWebProvider:
    """Spotify의 인가 코드 흐름으로 통신한다. SpotifyProvider 포트를 구조적으로 만족한다."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """transport는 테스트가 httpx.MockTransport를 넣는 자리다.

        없으면 httpx의 기본 전송을 쓴다. redirect_uri는 동의 화면의 주소와 코드 교환에 같은 값으로
        쓴다.
        """
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._transport = transport

    def ensure_configured(self) -> None:
        """설정이 맞을 때 만든 어댑터이므로 아무 일도 하지 않는다. 네트워크에 요청하지 않는다."""

    def authorization_url(self, *, state: str) -> str:
        """Spotify 동의 화면의 주소. 매개변수는 docs/API.md 4.13절의 예시에 있는 여섯 개뿐이다.

        주소를 만들기만 하고 요청하지 않으며, client secret을 담지 않는다.
        """
        params = {
            "client_id": self._client_id,
            "response_type": "code",
            "redirect_uri": self._redirect_uri,
            "scope": SCOPE,
            "state": state,
            # 전에 동의한 사용자에게도 동의 화면을 다시 보여, 어느 계정을 연결하는지 확인하게 한다.
            "show_dialog": "true",
        }
        # docs/API.md 4.13절의 예시처럼 공백은 `+`가 아니라 `%20`으로, `/`와 `:`도 인코딩해서 쓴다.
        # urlencode는 quote에 safe=""를 넘긴다.
        return f"{AUTHORIZATION_ENDPOINT}?{urlencode(params, quote_via=quote)}"

    async def exchange_code(self, code: str) -> SpotifyTokens:
        """인가 코드를 토큰으로 바꾼다. 실패는 모두 SpotifyError이며 연결이 끊겼다고 보지 않는다."""
        response = await self._request_tokens(
            "코드 교환",
            {
                "grant_type": "authorization_code",
                "code": code,
                # 동의 화면의 주소에 쓴 것과 같은 값이어야 Spotify가 교환을 받아들인다.
                "redirect_uri": self._redirect_uri,
            },
        )
        if response.status_code != 200:
            raise SpotifyError(f"코드 교환이 {response.status_code}(으)로 실패함")
        body = _loads_json_object(response.content)
        if body is None:
            raise SpotifyError("코드 교환의 응답이 JSON 객체가 아님")
        # 토큰은 암호화하거나 헤더로 보내므로 UTF-8로 바꿀 수 있는 값만 받는다.
        access_token = _encodable_text(body.get("access_token"))
        refresh_token = _encodable_text(body.get("refresh_token"))
        # 권한은 저장하므로 데이터베이스가 담을 수 있는 글자만 받는다.
        scope = _storable_text(body.get("scope"))
        if access_token is None or refresh_token is None or scope is None:
            fields = {"access_token": access_token, "refresh_token": refresh_token, "scope": scope}
            missing = ", ".join(name for name, value in fields.items() if value is None)
            raise SpotifyError(f"코드 교환의 응답에 쓸 수 있는 {missing}이(가) 없음")
        # 권한은 Spotify가 응답한 값 그대로다. 요청한 SCOPE가 아니다.
        return SpotifyTokens(access_token=access_token, refresh_token=refresh_token, scope=scope)

    async def is_registered(self, access_token: str) -> bool:
        """프로필의 주소를 한 번 불러 200이면 True, 403이면 False다. 그 밖에는 SpotifyError다.

        응답의 본문은 읽어 쓰지 않고, 돌려주지도 로그에 남기지도 않는다.
        """
        response = await self._send(
            "등록 확인",
            "GET",
            PROFILE_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if response.status_code == 200:
            return True
        if response.status_code == 403:
            return False
        raise SpotifyError(f"등록 확인이 {response.status_code}(으)로 실패함")

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        """refresh token으로 access token을 받는다. 새 refresh token은 응답에 있을 때에만 담는다."""
        response = await self._request_tokens(
            "토큰 갱신", {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        if response.status_code != 200:
            # 상태 코드만 보고 가르지 않는다. 일시적인 실패를 끊어진 연결로 보면 연결이 지워진다.
            error_body = _loads_json_object(response.content)
            if error_body is not None and error_body.get("error") == _REVOKED_GRANT_ERROR:
                raise SpotifyGrantRevokedError(
                    f"토큰 갱신이 {response.status_code}(으)로 실패함(invalid_grant)"
                )
            raise SpotifyError(f"토큰 갱신이 {response.status_code}(으)로 실패함")
        body = _loads_json_object(response.content)
        if body is None:
            raise SpotifyError("토큰 갱신의 응답이 JSON 객체가 아님")
        access_token = _encodable_text(body.get("access_token"))
        if access_token is None:
            raise SpotifyError("토큰 갱신의 응답에 쓸 수 있는 access_token이 없음")
        expires_in = _lifetime_seconds(body.get("expires_in"))
        if expires_in is None:
            raise SpotifyError("토큰 갱신의 응답에 0보다 크고 1년 이하인 정수인 expires_in이 없음")
        # 비어 있지 않은 문자열이 아니면 새 refresh token이 없는 것이다. 값이 있는데 UTF-8로 바꿀 수
        # 없으면 없는 것으로 넘기지 않고 해석할 수 없는 응답으로 본다.
        new_refresh_token = _nonempty_text(body.get("refresh_token"))
        if new_refresh_token is not None and _encodable_text(new_refresh_token) is None:
            raise SpotifyError("토큰 갱신의 응답에 쓸 수 있는 refresh_token이 없음")
        return SpotifyAccessToken(
            access_token=access_token,
            expires_in_seconds=expires_in,
            # 없으면 None이다. 보낸 옛 값을 새 값인 것처럼 담지 않는다.
            refresh_token=new_refresh_token,
        )

    async def _request_tokens(self, purpose: str, form: Mapping[str, str]) -> httpx.Response:
        """토큰의 주소에 폼 본문을 POST로 보낸다. Client ID와 secret은 Basic 헤더로만 보낸다."""
        authorization = _basic_authorization(self._client_id, self._client_secret)
        if authorization is None:
            raise SpotifyError(f"{purpose}: Client ID나 secret을 UTF-8로 바꿀 수 없음")
        return await self._send(
            purpose,
            "POST",
            TOKEN_ENDPOINT,
            headers={"Authorization": authorization},
            data=form,
        )

    async def _send(
        self,
        purpose: str,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        data: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """요청을 한 번 보내고 응답을 돌려준다. 리디렉션은 따라가지 않고 그 응답을 그대로 돌려준다.

        통신의 실패(시간 초과, 연결 실패, 그 밖의 httpx의 예외)와 보낼 수 없는 헤더(ValueError)는
        예외의 종류만 적은 SpotifyError다. 원래의 예외는 원인으로 잇지 않는다. 헤더의 값을 담고 있을
        수 있기 때문이다.
        """
        failure: str
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=REQUEST_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                return await client.request(method, url, headers=headers, data=data)
        except (httpx.HTTPError, ValueError) as error:
            failure = type(error).__name__
        raise SpotifyError(f"{purpose}: Spotify와 통신하지 못함({failure})")


def _not_configured(problems: Sequence[str]) -> SpotifyNotConfiguredError:
    """문제가 된 설정값의 이름을 로그에 남기고, 이름만 담은 포트의 예외를 돌려준다.

    값은 로그에도 예외의 문구에도 남기지 않는다.
    """
    names = ", ".join(problems)
    logger.error("Spotify 연결의 설정값이 비어 있거나 맞지 않아 쓸 수 없다: %s", names)
    return SpotifyNotConfiguredError(f"Spotify 연결의 설정값이 비어 있거나 맞지 않다: {names}")


class UnconfiguredSpotifyProvider:
    """설정이 맞지 않아 쓸 수 없는 SpotifyProvider. 포트를 구조적으로 만족한다.

    다섯 기능 모두 부를 때마다 문제가 된 설정값의 이름을 로그에 남기고 SpotifyNotConfiguredError를
    던진다. 네트워크에 요청하지 않는다. 서버는 이 상태로도 뜨며, Spotify 연결의 경로만
    실패한다(ADR-073).
    """

    def __init__(self, problems: Sequence[str]) -> None:
        """problems는 문제가 된 설정값의 이름(SPOTIFY_CLIENT_ID 같은 환경변수 이름)이다."""
        self._problems = tuple(problems)

    def ensure_configured(self) -> None:
        raise _not_configured(self._problems)

    def authorization_url(self, *, state: str) -> str:
        raise _not_configured(self._problems)

    async def exchange_code(self, code: str) -> SpotifyTokens:
        raise _not_configured(self._problems)

    async def is_registered(self, access_token: str) -> bool:
        raise _not_configured(self._problems)

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        raise _not_configured(self._problems)


class UnconfiguredTokenCipher:
    """설정이 맞지 않아 쓸 수 없는 TokenCipher. 포트를 구조적으로 만족한다.

    두 기능 모두 부를 때마다 문제가 된 설정값의 이름을 로그에 남기고 SpotifyNotConfiguredError를
    던진다. 암호화 키만이 아니라 세 값을 함께 보고 정하므로, Client ID만 비어도 이 구현체다.
    """

    def __init__(self, problems: Sequence[str]) -> None:
        """problems는 문제가 된 설정값의 이름이다."""
        self._problems = tuple(problems)

    def encrypt(self, plaintext: str) -> str:
        raise _not_configured(self._problems)

    def decrypt(self, ciphertext: str) -> str:
        raise _not_configured(self._problems)


def spotify_setting_problems(settings: Settings) -> tuple[str, ...]:
    """문제가 된 Spotify의 설정값의 이름. 문제가 없으면 빈 튜플이다.

    순서는 SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_TOKEN_ENCRYPTION_KEY다. 문제는 값이
    비어 있는 것과, 암호화 키가 Fernet의 키가 아닌 것이다. 이름만 돌려주고 값은 돌려주지 않는다.
    """
    key = settings.spotify_token_encryption_key.get_secret_value()
    checks = (
        (_CLIENT_ID, bool(settings.spotify_client_id)),
        (_CLIENT_SECRET, bool(settings.spotify_client_secret.get_secret_value())),
        (_ENCRYPTION_KEY, bool(key) and is_fernet_key(key)),
    )
    return tuple(name for name, usable in checks if not usable)


def spotify_provider_from_settings(settings: Settings) -> SpotifyProvider:
    """설정으로 SpotifyProvider를 만든다. create_app()이 set_spotify_provider_factory로 넣는다.

    세 값에 문제가 없으면 SpotifyWebProvider를, 하나라도 있으면 UnconfiguredSpotifyProvider를
    돌려준다. 암호화 키만 틀려도 그렇다. 설정이 어떻든 만드는 일은 실패하지 않는다(ADR-073).
    """
    problems = spotify_setting_problems(settings)
    if problems:
        return UnconfiguredSpotifyProvider(problems)
    return SpotifyWebProvider(
        client_id=settings.spotify_client_id,
        client_secret=settings.spotify_client_secret.get_secret_value(),
        # 돌아올 주소는 FRONTEND_URL로만 만든다(ADR-074, INFRA.md 3.10절).
        redirect_uri=settings.frontend_url + CALLBACK_PATH,
    )


def token_cipher_from_settings(settings: Settings) -> TokenCipher:
    """설정으로 TokenCipher를 만든다. create_app()이 set_token_cipher_factory로 넣는다.

    세 값에 문제가 없으면 FernetTokenCipher를, 하나라도 있으면 UnconfiguredTokenCipher를 돌려준다.
    Client ID만 비어도 그렇다. 키는 미리 가렸으므로 만드는 일은 실패하지 않는다(ADR-073).
    """
    problems = spotify_setting_problems(settings)
    if problems:
        return UnconfiguredTokenCipher(problems)
    return FernetTokenCipher(settings.spotify_token_encryption_key.get_secret_value())
