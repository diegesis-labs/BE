"""반응 기록의 요청 형식(docs/API.md 4.8절의 POST /api/recommendations/{id}/events, E7 S7.3).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다. 본문의 모르는 필드는
  다른 경로처럼 무시한다.
- 두 필드 모두 기본값을 두지 않는다. 빠진 필드는 400이다. 기본값이 있으면 OpenAPI 문서에서 없어도
  되는 필드가 되고, 프론트엔드의 실수가 조용히 기본값의 반응으로 바뀌기 때문이다.
- type은 포트의 ReactionType(app/core/ports.py)을 그대로 쓴다. 여섯 값 가운데 하나인 문자열만
  받으며, 대소문자가 다른 값, 계약에 없는 값, 빈 문자열, null, 문자열이 아닌 값은 400이다. 값을
  소문자로 바꾸거나 다듬지 않는다. 문서에는 여섯 값의 enum으로 실린다.
- position_ms는 공통 층의 BodyInt(JSON의 정수만)에 0 이상 2147483647 이하의 범위를 더한 것이다.
  문자열 "1", true, 1.5, null, 음수, 상한을 넘는 정수는 400이다. 상한은 playback_events.position_ms
  (integer)가 담을 수 있는 가장 큰 값이다. 그보다 큰 값이 데이터베이스의 오류로 500이 되면 안 되기
  때문이다(ADR-054, ADR-078). 문서에는 minimum과 maximum이 있는 integer로 실린다.
- 이 형식은 app/core/json_body.py의 json_body로 관문 뒤에 읽으므로 다른 모델을 품지 않는다
  (ADR-076).
- 클래스 이름은 다른 폴더의 형식과 겹치지 않게 둔다. 이름이 겹치면 FastAPI가 OpenAPI 문서의 타입
  이름에 모듈 경로(app__...)를 붙인다.
- 선언만 둔다. 판정하거나 변환하는 로직을 넣지 않는다.
"""

from typing import Annotated

from pydantic import BaseModel, Field

from app.core.ports import ReactionType
from app.core.schemas import BodyInt


class ReactionRequest(BaseModel):
    """POST /api/recommendations/{id}/events의 요청 본문.

    반응의 종류와 그 순간의 곡 전체에서의 재생 위치(밀리초)다. 두 필드 모두 반드시 있어야 한다.
    """

    type: ReactionType
    position_ms: Annotated[BodyInt, Field(ge=0, le=2147483647)]
