"""Spotify 연결의 응답 형식(docs/API.md 4.13절, E6 S6.8 T6.8.3).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다. 연결했는지, 동의한
  권한, refresh token, 만료까지 남은 초는 응답에 담지 않는다(ADR-073).
- 어느 필드에도 기본값을 두지 않는다. 그래서 OpenAPI 문서에서 모든 필드가 required로 실린다.
- 시각은 app/core/schemas.py의 UtcDateTime으로 담는다. UTC의 초 단위이며 Z로 끝난다(ADR-055).
- 클래스 이름은 Spotify로 시작하게 지어 다른 폴더의 형식과 겹치지 않게 둔다. 이름이 겹치면 FastAPI가
  OpenAPI 문서의 타입 이름에 모듈 경로(app__...)를 붙인다.
- 선언만 둔다. 판정하거나 변환하는 로직을 넣지 않는다. 연결의 시작, 토큰 말고 두 경로(콜백, 연결
  끊기)에는 응답 본문이 없다.
"""

from pydantic import BaseModel

from app.core.schemas import UtcDateTime


class SpotifyConnectResponse(BaseModel):
    """POST /api/spotify/connect의 응답. 브라우저를 보낼 Spotify의 동의 화면 주소다."""

    authorization_url: str


class SpotifyTokenResponse(BaseModel):
    """POST /api/spotify/token의 응답. 재생에 쓸 access token과 그 만료 시각이다."""

    access_token: str
    expires_at: UtcDateTime
