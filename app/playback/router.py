"""반응 기록의 경로(docs/API.md 4.8절의 POST /api/recommendations/{id}/events, E7 S7.3).

선곡 기록을 찾고, 반응을 기록하고, 좋아요와 싫어요의 상태를 바꾸는 일은 service
(app/playback/service.py)가 한다. 경로는 관문을 통과한 요청의 선곡 ID와 본문을 service에 넘기기만
한다. 이 모듈이 지키는 것은 다음과 같다.

- 사용자 관문(require_user)을 라우터의 dependencies로 건다. FastAPI는 경로의 dependencies를 경로
  함수의 매개변수보다 먼저 풀므로, 관문을 통과하지 못한 요청은 저장소를 부르지 않고, 쿠키 없이
  보낸 요청은 id가 UUID가 아니어도 400이 아니라 401이다. 관문은 역할을 보지 않으므로 user와 admin이
  같은 응답을 받는다(API.md 2.2절). 상태를 바꾸는 요청이므로 관문보다 앞에서 출처 확인을 거친다
  (API.md 2.4절, app/core/origin.py). 이 경로에 따로 걸지 않는다.
- JSON 본문은 경로 함수의 매개변수로 선언하지 않고 공통 층의 json_body(ReactionRequest)를 의존성으로
  받는다. 본문을 매개변수로 받으면 FastAPI가 관문보다 먼저 본문을 해석해, 로그인하지 않은 요청의
  깨진 JSON에 401이 아니라 400이 나가기 때문이다(ADR-076). 요청 본문과 그 400은 json_body_openapi가
  문서에 싣는다.
- 경로의 매개변수 이름은 id다(API.md 4.8절). FastAPI가 UUID로 검증하므로 UUID가 아닌 id는 400
  VALIDATION_ERROR이고 detail의 field가 id다. 본문도 함께 틀리면 detail에는 본문의 항목만 담기고
  id의 항목은 담기지 않는다(API.md 4.8절). json_body가 의존성 안에서 본문의 오류를 바로 올리고,
  FastAPI는 의존성을 경로 매개변수보다 먼저 풀기 때문이다. 그런 선곡 기록이 없는 것으로 보아 404를
  내지 않는다.
- 검증은 형식(400, 경로의 id와 본문), 선곡 기록(404)의 순서다(API.md 4.8절의 그림). 형식은
  FastAPI와 json_body가 가리고, 형식이 틀린 요청은 선곡 기록을 찾지 않는다. 경로는 선곡 기록을
  찾거나 상태를 판단하지 않는다. 본문의 두 값을 Reaction에 받은 그대로 담아 선곡 ID, 쿠키의 사용자의
  ID와 함께 service.record에 넘기기만 한다. service가 올리는 NOT_FOUND는 raises로 적는다(ADR-052).
- 사용자의 ID는 require_user로 받는다. 라우터의 dependencies에 건 관문과 같은 함수이므로 FastAPI가
  한 요청에서 한 번만 푼다. 본문이나 주소에서 받지 않는다.
- 성공은 본문이 없는 204다. 문서의 오류는 400, 401, 403(NOT_ALLOWED, ORIGIN_MISMATCH), 404,
  500이다.
- service는 get_reaction_service가 요청마다 만든다. 대상 찾기(ReactionTargetReader)는
  app/recommendation/repository.py의 get_recommendation_repository가, 반응과 상태(ReactionStore)는
  app/playback/repository.py의 get_playback_repository가 내주는 구현체를 넣는다(ADR-033, ADR-078).
  두 저장소의 세션은 요청의 세션 하나이므로, 반응의 행과 상태의 변경은 함께 저장되거나 함께
  되돌려진다. 경로는 커밋하지 않고 세션을 열지 않는다. 요청의 세션(get_db_session)이 경로 함수가
  끝난 뒤 커밋하고, 예외가 나면 되돌린다(ADR-072). 테스트는 app.dependency_overrides로 두 저장소나
  get_reaction_service를 바꾼다.
- service가 올린 예외를 잡지 않는다. 반응의 행이나 상태의 변경이 실패하면 앱 전체의 처리기가 500
  INTERNAL_ERROR로 답하고, 반응의 행도 되돌려진다. 상태를 바꾸지 못했는데 204로 답하지 않는다
  (ADR-077).
- 로그는 service가 남긴다. 경로는 로그를 남기지 않는다.
- app/에서는 app/core/, 두 폴더의 저장소, 같은 폴더의 schemas와 service만 import한다. 다른 폴더의
  service와 어댑터를 import하지 않으며, 스트리밍 서비스의 이름을 이 모듈에 적지 않는다(ADR-075).
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.errors import NOT_FOUND, raises
from app.core.gate import CurrentUser, require_user
from app.core.json_body import json_body, json_body_openapi
from app.playback.repository import PlaybackRepository, get_playback_repository
from app.playback.schemas import ReactionRequest
from app.playback.service import Reaction, ReactionService
from app.recommendation.repository import (
    RecommendationRepository,
    get_recommendation_repository,
)

router = APIRouter(
    prefix="/api/recommendations", tags=["playback"], dependencies=[Depends(require_user)]
)


def get_reaction_service(
    targets: Annotated[RecommendationRepository, Depends(get_recommendation_repository)],
    store: Annotated[PlaybackRepository, Depends(get_playback_repository)],
) -> ReactionService:
    """반응 기록 service. FastAPI 의존성이다.

    요청의 선곡 기록 저장소(대상 찾기)와 반응 기록 저장소(반응과 상태)로 만든다. 두 저장소의 세션은
    요청의 세션 하나이며, 첫 질의를 보낼 때 데이터베이스에 접속한다(get_db_session).
    """
    return ReactionService(targets=targets, store=store)


ReactionServiceDependency = Annotated[ReactionService, Depends(get_reaction_service)]


@router.post("/{id}/events", status_code=204, openapi_extra=json_body_openapi(ReactionRequest))
@raises(NOT_FOUND)
async def record_reaction(
    id: UUID,
    body: Annotated[ReactionRequest, Depends(json_body(ReactionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: ReactionServiceDependency,
) -> None:
    """그 사용자의 선곡 기록 id에 반응 하나를 기록한다. 성공하면 본문 없이 204다."""
    await service.record(id, user.id, Reaction(type=body.type, position_ms=body.position_ms))
