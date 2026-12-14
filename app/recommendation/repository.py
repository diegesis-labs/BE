"""선곡 기록을 저장하고, 선곡 ID와 사용자로 그 기록의 장면과 반응의 대상을 찾고, 이름으로 임베딩
모델을 찾는 repository.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역에, 포트의 약속은 app/core/ports.py의
RecommendationStore와 ReactionTargetReader에 있다. 제약을 그렇게 정한 이유는 docs/ADR.md의
ADR-071에, 이 저장소를 app/recommendation/에 두는 이유는 ADR-070에, 판단의 세부는 ADR-072에, 반응의
대상을 이 저장소가 찾는 이유는 ADR-078에 있다. recommendations를 읽는 저장소는 이 저장소 하나다. 이
모듈이 지키는 것은 다음과 같다.

- 커밋하지 않는다. commit, rollback, begin을 부르지 않는다. 트랜잭션의 경계는
  get_db_session(app/core/database.py)이 정한다. 음원 주소의 서명이나 저장이 실패한 요청에서 선곡
  기록이 한 줄도 남지 않아야 하기 때문이다(ADR-072).
- 후보들의 저장(save_candidates)은 SQL 한 문장이다. 받은 후보를 모두 한 INSERT로 넣고, 후보마다나
  뽑힌 이유마다 문장을 나누지 않으며, 후보 목록의 ID를 만드는 문장을 따로 보내지 않는다. 후보가
  없으면 문장을 보내지 않는다. 위치 알림의 play가 관문 뒤에 보내는 문장의 수가 후보의 수와 상관없이
  같아야 하기 때문이다.
- rank_idx는 받은 순서대로 0부터다. 지정 곡과 임베딩이 어떤 순서로 섞여 있어도 받은 자리가 그 행의
  rank_idx이며, 돌려주는 선곡 ID도 받은 순서다. RETURNING이 돌려주는 행의 순서에 기대지 않고
  rank_idx로 맞춘다.
- 선곡 ID와 candidate_list_id는 데이터베이스가 만든다(gen_random_uuid()). 선곡 ID는 열의 기본값이고,
  candidate_list_id는 문장 안의 공통 테이블 식에서 한 번만 만들어 모든 행이 함께 쓴다. 그래서 한
  번의 호출로 넣은 행은 candidate_list_id가 같고 호출마다 다르다. app/에서 임의의 값을 만드는 곳은
  app/core/security.py 하나다.
- 모든 행에 받은 사용자, 장면, 모델을 남긴다. 지정 곡의 행에도 모델을 남긴다(ADR-071).
- 지정 곡의 쌍을 서비스의 열로 옮기는 일은 등록표(app/core/streaming.py)의 fields_from_refs로만
  한다. 이 파일에는 서비스의 이름과 필드 이름을 적지 않는다. 등록표가 돌려준 필드를 걸러 내지 않고
  그대로 열 이름으로 담으므로, 표에 줄을 더하면서 테이블에 열을 더하지 않으면 저장이 예외로
  실패한다. 그 서비스의 곡 ID를 버린 채 저장되지 않는다(ADR-075).
- 검증을 마친 값만 받는다. 사용자, 장면, 모델, 곡, 구간이 있는지를 먼저 읽어 확인하지 않는다. 없는
  대상을 가리키면 외래 키 위반이, 쌍이 없는 지정 곡 후보면 CHECK 위반이 그대로 올라간다.
- 선곡 ID로 장면을 찾을 때(find_scene_id)는 선곡 ID와 사용자를 함께 조건으로 둔다. 없는 선곡 ID와
  다른 사용자의 선곡 ID는 구별되지 않고 둘 다 None이다(ADR-072). 장면이 책의 최신 버전의 것인지는
  보지 않으며, 행을 잠그지 않는다.
- 반응의 대상을 찾을 때(find_reaction_target)도 선곡 ID와 사용자를 함께 조건으로 두며, 그 밖의 것은
  다음과 같다(ADR-077, ADR-078).
  - SQL 한 문장이다. 곡, 구간, 서비스의 열을 함께 읽고, 기록이 있는지 먼저 따로 읽지 않는다. 행을
    잠그지 않는다. 없는 선곡 ID와 다른 사용자의 선곡 ID는 둘 다 None이다.
  - 서비스의 열은 등록표의 streaming_fields가 돌려준 필드마다 테이블의 열을 이름으로 골라 읽는다.
    표의 필드 가운데 이 테이블에 열이 없는 것을 걸러 내지 않으므로, 표에 줄을 더하면서 열을 더하지
    않으면 저장과 같이 읽기도 예외로 실패한다(ADR-075).
  - 읽은 서비스의 열은 등록표의 read_refs로 쌍으로 바꾸고, invalid_fields는 보지 않는다. 형식에 맞지
    않는 저장값은 쌍이 없는 것으로 읽고 예외를 올리지 않는다. 그런 지정 곡의 기록은 None이 아니라
    곡, 구간, 쌍이 모두 없는 대상이다. 그 기록에 온 반응도 평가 자료로 남기기 위해서다(ADR-078).
    책 저장소가 저장된 언급된 곡을 읽는 방식과 같다.
  - 대상의 곡과 구간은 저장된 열 그대로다. 뽑힌 이유(selection_reason)를 보고 값을 지우거나 채우지
    않는다. 임베딩의 행에는 곡과 구간만, 지정 곡의 행에는 서비스의 열만 있다는 것은 테이블의 CHECK가
    지킨다.
- 반응과 상태의 테이블(playback_events, likes, dislikes)은 읽거나 쓰지 않는다. 그 테이블은
  app/playback/의 저장소만 다루며, 이 모듈은 app/playback/을 import하지 않는다(ADR-078).
- 임베딩 모델은 부를 때마다 embedding_models를 읽는다. 모델의 목록이나 찾은 결과를 담아 두지 않는다.
  SQL로 넣거나 뺀 모델이 다음 호출부터 반영되어야 한다(ADR-043). 이름은 글자 그대로 견준다.
- 데이터베이스가 담을 수 없는 이름(U+0000이나 짝이 없는 서로게이트가 든 문자열)은 문장을 보내기
  전에 가려 None으로 다룬다. 질의의 예외를 잡아 바꾸지 않는다. 실패한 문장은 그 트랜잭션의 뒤 문장을
  모두 실패시키기 때문이다(ADR-054).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import DbSession
from app.core.models import EmbeddingModelModel
from app.core.ports import CandidateToStore, DesignatedCandidate, ReactionTarget
from app.core.streaming import fields_from_refs, read_refs, streaming_fields
from app.recommendation.models import RecommendationModel

# PostgreSQL의 text가 담을 수 없는 글자. U+0000과 짝이 없는 서로게이트(UTF-8로 나타낼 수 없다)다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")


class RecommendationRepository:
    """RecommendationStore와 ReactionTargetReader(app/core/ports.py)를 구조적으로 만족한다.

    공개 기능은 두 포트의 넷(find_embedding_model_id, save_candidates, find_scene_id,
    find_reaction_target)뿐이다. 선곡 기록을 나열하거나 지우는 기능, 사용자 없이 선곡 ID만으로 찾는
    기능은 두지 않는다.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_embedding_model_id(self, name: str) -> int | None:
        """이름이 글자 그대로 같은 임베딩 모델의 ID. 없으면 None이다. 부를 때마다 읽는다."""
        if not _storable_text(name):
            return None
        return await self._session.scalar(
            select(EmbeddingModelModel.id).where(EmbeddingModelModel.name == name)
        )

    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]:
        """후보들을 한 후보 목록의 기록으로 한 문장에 넣고, 선곡 ID를 받은 순서대로 돌려준다."""
        if not candidates:
            return []
        # 한 문장 안에서 한 번만 만든 값을 모든 행이 함께 쓴다. 행마다 gen_random_uuid()를 적으면
        # 행마다 다른 값이 들어간다.
        candidate_list = select(func.gen_random_uuid().label("id")).cte("candidate_list")
        candidate_list_id = select(candidate_list.c.id).scalar_subquery()
        rows = [
            {
                "user_id": user_id,
                "scene_id": scene_id,
                "candidate_list_id": candidate_list_id,
                "rank_idx": rank_idx,
                "embedding_model_id": embedding_model_id,
                **_columns_of(candidate),
            }
            for rank_idx, candidate in enumerate(candidates)
        ]
        result = await self._session.execute(
            insert(RecommendationModel)
            .values(rows)
            .returning(RecommendationModel.rank_idx, RecommendationModel.id)
        )
        ids_by_rank = {row.rank_idx: row.id for row in result}
        return [ids_by_rank[rank_idx] for rank_idx in range(len(candidates))]

    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None:
        """선곡 ID와 사용자가 모두 맞는 선곡 기록의 장면 ID. 그런 기록이 없으면 None이다."""
        return await self._session.scalar(
            select(RecommendationModel.scene_id).where(
                RecommendationModel.id == recommendation_id,
                RecommendationModel.user_id == user_id,
            )
        )

    async def find_reaction_target(
        self, recommendation_id: UUID, user_id: UUID
    ) -> ReactionTarget | None:
        """선곡 ID와 사용자가 모두 맞는 선곡 기록의 반응의 대상. 그런 기록이 없으면 None이다.

        곡, 구간, 서비스의 열을 SQL 한 문장으로 읽는다. 서비스의 열은 등록표의 필드마다 이름으로
        고르므로, 이 테이블에 없는 필드가 표에 있으면 문장을 보내기 전에 예외로 실패한다. 형식에
        맞지 않는 서비스의 값은 쌍이 없는 것으로 읽는다(ADR-078).
        """
        fields = streaming_fields()
        service_columns = [RecommendationModel.__table__.c[field] for field in fields]
        row = (
            await self._session.execute(
                select(
                    RecommendationModel.track_id,
                    RecommendationModel.segment_id,
                    *service_columns,
                ).where(
                    RecommendationModel.id == recommendation_id,
                    RecommendationModel.user_id == user_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        values = tuple(row)
        stored = dict(zip(fields, values[2:], strict=True))
        return ReactionTarget(track_id=values[0], segment_id=values[1], refs=read_refs(stored).refs)


def _columns_of(candidate: CandidateToStore) -> dict[str, Any]:
    """뽑힌 이유에 따라 채우는 열. 여러 행을 한 문장으로 넣으려면 모든 행이 같은 키를 가져야 하므로,
    해당하지 않는 열도 None으로 담는다.

    서비스의 열은 등록표의 fields_from_refs가 정한다. 지정 곡은 그 쌍으로, 임베딩은 빈 쌍으로 채워
    모든 서비스의 열이 None이다. 유사도는 받은 값 그대로 넣는다.
    """
    if isinstance(candidate, DesignatedCandidate):
        return {
            "selection_reason": "designated",
            "track_id": None,
            "segment_id": None,
            "similarity": None,
            **fields_from_refs(candidate.refs),
        }
    return {
        "selection_reason": "embedding",
        "track_id": candidate.track_id,
        "segment_id": candidate.segment_id,
        "similarity": candidate.similarity,
        **fields_from_refs(()),
    }


def _storable_text(value: str) -> bool:
    """데이터베이스의 text에 담을 수 있는 문자열인지. 담을 수 없으면 그 값의 행도 있을 수 없다."""
    return _UNSTORABLE_CHARACTER.search(value) is None


def get_recommendation_repository(session: DbSession) -> RecommendationRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return RecommendationRepository(session)
