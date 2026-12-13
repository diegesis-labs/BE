"""반응 기록의 경로(docs/API.md 4.8절의 POST /api/recommendations/{id}/events, E7 S7.3)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.errors import NOT_FOUND, raises
from app.core.gate import CurrentUser, require_user
from app.core.json_body import json_body, json_body_openapi
from app.playback.repository import PlaybackRepository, get_playback_repository
from app.playback.schemas import ReactionRequest
from app.playback.service import ReactionService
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
    raise NotImplementedError


ReactionServiceDependency = Annotated[ReactionService, Depends(get_reaction_service)]


@router.post("/{id}/events", status_code=204, openapi_extra=json_body_openapi(ReactionRequest))
@raises(NOT_FOUND)
async def record_reaction(
    id: UUID,
    body: Annotated[ReactionRequest, Depends(json_body(ReactionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: ReactionServiceDependency,
) -> None:
    raise NotImplementedError
