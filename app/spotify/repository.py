"""사용자의 Spotify 연결을 잠그고 읽고, 넣거나 바꾸고, 지우는 repository.

스키마는 docs/ARCHITECTURE.md 6절의 사용자 영역("Spotify 연결")에, 포트의 약속은
app/core/ports.py의 SpotifyConnectionStore에, 토큰 발급과 연결 해제가 연결을 잠그고 읽는 까닭은
docs/API.md 4.13절의 동작 순서에 있다. 그렇게 정한 이유는 docs/ADR.md의 ADR-073에, 서비스마다 따로
두는 이유는 ADR-075에, 의존성 함수를 이 파일에 두는 이유는 ADR-033에 있다. 이 모듈이 지키는 것은
다음과 같다.

- 받고 돌려주는 토큰은 암호문뿐이다. 받은 문자열을 그대로 저장하고 저장된 문자열을 그대로
  돌려준다. 암호화하지도 복호화하지도 않으며, 평문의 토큰을 받는 기능이 없다. 그래서 암호화하는
  어댑터를 import하지 않는다(ADR-073).
- 커밋하지 않는다. commit, rollback, begin을 부르지 않는다. 트랜잭션의 경계는
  get_db_session(app/core/database.py)이 정한다. 잠그고 읽은 줄의 잠금은 그 트랜잭션이 끝날 때
  풀린다. 저장소가 커밋하면 잠금이 일찍 풀려, 동시에 온 요청이 옛 암호문을 읽는다.
- 잠그고 읽는 기능(lock_connection)은 SELECT … FOR UPDATE로 그 사용자의 한 줄만 잠근다. 다른
  트랜잭션이 그 줄을 잠그고 있으면 끝날 때까지 기다린 뒤, 그때 저장된 값을 읽는다. NOWAIT이나
  SKIP LOCKED를 붙이지 않고 테이블을 잠그지 않는다. 연결이 없는 사용자는 잠글 줄이 없으므로
  기다리지 않고 None이다.
- 넣거나 바꾸는 기능(upsert_connection)은 INSERT … ON CONFLICT (user_id) DO UPDATE 한 문장이다.
  먼저 읽고 나서 넣거나 바꾸면, 동시에 온 두 요청이 둘 다 "없음"을 읽고 하나가 기본 키 위반으로
  실패한다. 지우고 다시 넣지 않는다. created_at이 바뀌기 때문이다. 이미 있는 줄은 암호문, 권한,
  updated_at만 바꾸고 created_at은 그대로 둔다.
- 암호문만 바꾸는 기능(update_refresh_token)은 암호문과 updated_at만 바꾼다. 권한은 그대로 두고,
  줄이 없으면 아무것도 바꾸지 않으며 줄을 새로 넣지 않는다.
- updated_at은 데이터베이스의 now()다. 파이썬의 시각을 넣지 않는다. created_at의 기본값과 같은
  시계여야 하기 때문이다.
- 네 기능 모두 조건에 사용자의 ID를 넣는다. 다른 사용자의 줄을 읽거나 바꾸거나 지우는 길이 없다.
- 기능마다 SQL 한 문장이다. 사용자가 있는지 먼저 읽어 확인하지 않는다. 없는 사용자로 넣으면 외래
  키 위반이 그대로 올라간다.
- 포트에 없는 기능을 두지 않는다. 잠그지 않고 읽는 기능, 연결했는지만 답하는 기능, 모든 연결을
  나열하는 기능이 없다(ADR-073). 서비스의 이름을 인자로 받지 않는다(ADR-075).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import DbSession
from app.core.ports import SpotifyConnection
from app.spotify.models import SpotifyConnectionModel


class SpotifyRepository:
    """SpotifyConnectionStore를 구조적으로 만족한다(app/core/ports.py).

    세션 하나를 받아 쓰고, 커밋하지 않는다.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_connection(self, user_id: UUID) -> SpotifyConnection | None:
        """그 사용자의 연결 한 줄을 SELECT … FOR UPDATE로 잠그고 읽는다. 없으면 None이다."""
        row = (
            await self._session.execute(
                select(
                    SpotifyConnectionModel.refresh_token_encrypted,
                    SpotifyConnectionModel.scope,
                )
                .where(SpotifyConnectionModel.user_id == user_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            return None
        return SpotifyConnection(
            refresh_token_encrypted=row.refresh_token_encrypted, scope=row.scope
        )

    async def upsert_connection(
        self, user_id: UUID, *, refresh_token_encrypted: str, scope: str
    ) -> None:
        """그 사용자의 연결을 넣거나, 이미 있으면 암호문, 권한, updated_at만 바꾼다. 문장 하나다.

        넣을 때 created_at은 데이터베이스의 기본값이다. updated_at은 넣을 때에도 바꿀 때에도
        now()다.
        """
        statement = pg_insert(SpotifyConnectionModel).values(
            user_id=user_id,
            refresh_token_encrypted=refresh_token_encrypted,
            scope=scope,
            updated_at=func.now(),
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[SpotifyConnectionModel.user_id],
                set_={
                    "refresh_token_encrypted": statement.excluded.refresh_token_encrypted,
                    "scope": statement.excluded.scope,
                    "updated_at": func.now(),
                },
            )
        )

    async def update_refresh_token(self, user_id: UUID, refresh_token_encrypted: str) -> None:
        """그 사용자의 연결의 암호문과 updated_at만 바꾼다. 연결이 없으면 아무것도 바꾸지 않는다."""
        await self._session.execute(
            update(SpotifyConnectionModel)
            .where(SpotifyConnectionModel.user_id == user_id)
            .values(refresh_token_encrypted=refresh_token_encrypted, updated_at=func.now())
        )

    async def delete_connection(self, user_id: UUID) -> None:
        """그 사용자의 연결만 지운다. 연결이 없어도 오류를 내지 않는다."""
        await self._session.execute(
            delete(SpotifyConnectionModel).where(SpotifyConnectionModel.user_id == user_id)
        )


def get_spotify_repository(session: DbSession) -> SpotifyRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return SpotifyRepository(session)
