"""Spotify 연결(spotify_connections)의 테이블 선언. 판정하는 로직은 두지 않는다.

스키마는 docs/ARCHITECTURE.md 6절의 사용자 영역("Spotify 연결")에 있고, 그렇게 정한 이유는
docs/ADR.md의 ADR-073에, 서비스마다 따로 두는 이유는 ADR-075에 있다.

- 사용자마다 한 줄이다. user_id가 기본 키이므로 유니크 제약이나 인덱스를 따로 두지 않는다. 인덱스는
  기본 키가 만드는 것 하나뿐이다. 읽기와 쓰기가 모두 기본 키로 찾는다.
- 담는 것은 암호화한 refresh token과 사용자가 동의한 권한뿐이다. access token, 만료 시각, Spotify의
  사용자 ID나 프로필을 담는 컬럼이 없다(ADR-073). 서비스의 이름을 담는 컬럼도 없다. 여러 서비스의
  연결을 함께 담는 테이블이 아니다(ADR-075).
- refresh_token_encrypted는 TokenCipher가 만든 암호문이며 길이를 제한하지 않는다(text).
- user_id의 외래 키는 ON DELETE CASCADE다. 사용자를 지우면 그 연결도 함께 지운다. users.id는
  테이블의 이름으로 가리키고 app/auth/를 import하지 않는다. 기능 폴더는 서로 import하지 않기
  때문이다(docs/ARCHITECTURE.md 8절). user_id의 타입을 직접 적어, users의 모델을 불러오지 않은
  채로도 이 모델로 문장을 만들 수 있게 한다.
- created_at의 기본값은 데이터베이스의 now()다. updated_at에는 기본값을 두지 않고, 저장소가 쓸
  때마다 now()를 적는다. 두 시각이 같은 시계(데이터베이스)에서 나와야 하기 때문이다.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base


class SpotifyConnectionModel(Base):
    """Spotify를 연결한 사용자마다 한 줄. 이 줄이 있으면 연결한 것이다(ADR-073)."""

    __tablename__ = "spotify_connections"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    refresh_token_encrypted: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
