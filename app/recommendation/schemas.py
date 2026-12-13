"""위치 알림의 요청과 응답의 형식(docs/API.md 4.7절의 POST /api/books/{book_id}/position, E6 S6.4).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다.
- 어느 필드에도 기본값을 두지 않는다. null이 될 수 있는 필드도 마찬가지다. 기본값이 있으면 OpenAPI
  문서에서 없어도 되는 필드가 되어, 프론트엔드가 문서로 만든 타입에서 undefined가 될 수 있고, 값이
  없는 필드가 응답에서 빠질 수 있기 때문이다. 그래서 응답의 모든 필드는 required로 실리고, 값이 없는
  것은 필드를 빼지 않고 null로 담는다(API.md 4.7절, ADR-069).
- 요청(PositionRequest)의 세 정수는 공통 층의 BodyInt다. JSON의 정수만 받고 범위의 제약을 걸지
  않는다. 없는 챕터는 service가 404로, 챕터의 범위 밖은 400으로 가린다(ADR-072).
  current_recommendation_id도 기본값이 없다. 필드가 빠진 본문은 400이고, null은 재생 중인 곡이
  없다는 뜻으로 받는다. 빠진 것을 null로 받으면 프론트엔드의 실수가 새 후보 목록으로 조용히
  바뀌기 때문이다. 이 형식은 app/core/json_body.py의 json_body로 읽으므로 다른 모델을 품지 않는다
  (ADR-076).
- 응답은 action으로 갈리는 두 모델이다. keep은 KeepResponse, play는 PlayResponse이며,
  PositionResponse는 둘의 합을 action으로 가른다. 그래서 keep의 본문은 action 하나뿐이고
  candidates가 없다. 두 모양을 한 모델로 합쳐 candidates를 선택 필드로 두지 않는다. 프론트엔드가
  OpenAPI 문서에서 만든 타입으로 action을 보고 갈래를 가르기 때문이다(ADR-052). 문서에는 두 모양이
  action으로 갈리는 합(oneOf와 discriminator)으로 실린다.
- 후보의 track은 뽑힌 이유와 관계없이 같은 필드를 가진다(ADR-069). 스트리밍 서비스의 필드
  (spotify_track_id)는 이름을 적어 선언한다. OpenAPI 문서에 실려야 프론트엔드가 문서에서 타입을
  만들 수 있기 때문이다. 등록표(app/core/streaming.py)에 서비스를 더하면 PositionTrack에 그 서비스의
  필드를 한 줄 더한다(ADR-075).
- 시각은 app/core/schemas.py의 UtcDateTime으로 담는다. UTC의 초 단위이며 Z로 끝난다(ADR-055).
- 클래스 이름은 다른 폴더의 형식과 겹치지 않게 둔다. 이름이 겹치면 FastAPI가 OpenAPI 문서의 타입
  이름에 모듈 경로(app__...)를 붙인다.
- 선언만 둔다. 판정하거나 변환하는 로직을 넣지 않는다.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.schemas import BodyInt, UtcDateTime


class PositionRequest(BaseModel):
    """POST /api/books/{book_id}/position의 요청 본문.

    곡을 받을 화면의 챕터 번호, 보이는 첫 문장과 마지막 문장의 문장 인덱스, 재생 중인 후보의 선곡
    ID다. 네 필드 모두 반드시 있어야 하며, current_recommendation_id는 재생 중인 곡이 없으면
    null이다.
    """

    chapter_no: BodyInt
    first_sentence_idx: BodyInt
    last_sentence_idx: BodyInt
    current_recommendation_id: UUID | None


class PositionSegment(BaseModel):
    """임베딩 후보의 구간이 곡 안에서 시작하고 끝나는 위치(밀리초)."""

    start_ms: int
    end_ms: int


class PositionTrack(BaseModel):
    """후보의 곡. 그 후보에 해당하지 않는 필드는 null이다(API.md 4.7절의 track 표).

    지정 곡 후보는 title, artist, spotify_track_id, liked, disliked만 값이 있을 수 있고, 임베딩
    후보는 spotify_track_id가 null이다. liked와 disliked는 응답을 만든 순간의 그 사용자의 상태이며,
    뽑힌 이유와 관계없이 언제나 true나 false다. 임베딩 후보는 그 곡의 좋아요와 그 구간의 싫어요이고,
    지정 곡 후보는 그 Spotify 곡의 좋아요와 싫어요다(ADR-077).
    """

    id: str | None
    title: str
    artist: str | None
    spotify_track_id: str | None
    audio_url: str | None
    audio_url_expires_at: UtcDateTime | None
    duration_ms: int | None
    segment: PositionSegment | None
    license: str | None
    attribution: str | None
    liked: bool
    disliked: bool


class PositionCandidate(BaseModel):
    """후보 목록의 후보 하나. recommendation_id는 그 후보의 선곡 ID다."""

    recommendation_id: UUID
    selection_reason: Literal["designated", "embedding"]
    track: PositionTrack


class KeepResponse(BaseModel):
    """지금 재생 중인 곡을 그대로 둔다는 200 응답. 본문은 action 하나뿐이다."""

    action: Literal["keep"]


class PlayResponse(BaseModel):
    """새 후보 목록의 200 응답. 후보가 하나도 없으면 candidates는 빈 목록이다."""

    action: Literal["play"]
    candidates: list[PositionCandidate]


# POST /api/books/{book_id}/position의 200 응답. action으로 두 모양 가운데 하나가 된다.
PositionResponse = Annotated[KeepResponse | PlayResponse, Field(discriminator="action")]
