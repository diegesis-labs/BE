"""여러 기능 폴더가 함께 쓰는 요청과 응답의 타입(ADR-059).

응답의 시각(UtcDateTime), 경로의 번호(PathInt), 요청 본문의 정수(BodyInt), 챕터 본문의 문단과
문장(Paragraph, Sentence)을 여기에 하나만 둔다. 한 기능 폴더만 쓰는 응답 형식은 그 폴더의
schemas.py에 둔다.
"""

import re
from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    PlainSerializer,
    WithJsonSchema,
)


def _utc_seconds(value: datetime) -> str:
    """UTC로 바꾸고 초보다 작은 값을 버린 YYYY-MM-DDTHH:MM:SSZ. 반올림하지 않는다(ADR-055)."""
    utc = value.astimezone(UTC).replace(microsecond=0, tzinfo=None)
    return utc.isoformat() + "Z"


# 응답에 담는 시각(docs/API.md 2.1절, ADR-055). 시간대가 있는 시각만 담을 수 있다. 시간대가 없는
# 시각은 어느 시간대인지 모르므로 담을 때 검증 오류로 거부한다. 담긴 값은 바꾸지 않고, JSON으로 낼
# 때에만 UTC의 초 단위로 바꾼다. FastAPI는 응답의 스키마를 직렬화 기준으로 만드므로, 직렬화
# 기준의 스키마도 date-time 형식의 문자열로 적는다.
UtcDateTime = Annotated[
    AwareDatetime,
    PlainSerializer(_utc_seconds, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]

# 경로의 번호로 받는 표기. [0-9]는 ASCII 숫자뿐이다. str.isdigit()와 정규식의 \d는 전각 숫자도
# 숫자로 본다.
_PATH_INT_NOTATION = re.compile(r"-?[0-9]+")
# int(str)는 sys.get_int_max_str_digits()(기본 4300)자리를 넘는 문자열을 거부한다. 자리 수는 이
# 타입이 보지 않으므로, 그보다 짧게 나누어 읽어 산술로 잇는다.
_DIGITS_PER_CHUNK = 1000


def _parse_path_int(value: object) -> object:
    """경로의 문자열을 정수로 바꾼다(ADR-058).

    ASCII 숫자와 맨 앞의 - 하나로만 된 표기일 때에만 바꾸고, 그 밖의 표기는 ValueError로 검증
    실패가 된다. 값의 범위는 보지 않는다. 0, 음수, 아주 큰 수는 정수이며, 그런 번호의 대상이 없는
    것은 404다(ADR-054). 문자열이 아닌 값은 그대로 넘겨 정수 검증에 맡긴다.
    """
    if not isinstance(value, str):
        return value
    if _PATH_INT_NOTATION.fullmatch(value) is None:
        raise ValueError("숫자와 맨 앞의 '-' 하나로만 적은 정수여야 합니다.")
    digits = value.removeprefix("-")
    number = 0
    for start in range(0, len(digits), _DIGITS_PER_CHUNK):
        chunk = digits[start : start + _DIGITS_PER_CHUNK]
        number = number * 10 ** len(chunk) + int(chunk)
    return -number if value.startswith("-") else number


# 경로의 번호(chapter_no, version_no). 경로 함수의 매개변수 타입으로 쓴다. 정수가 아닌 표기는 검증
# 실패이며, app/core/errors.py의 처리기가 400 VALIDATION_ERROR로 바꾼다. OpenAPI 문서에서는
# 정수다.
PathInt = Annotated[int, BeforeValidator(_parse_path_int)]

# 요청 본문의 정수(E6의 "못 박을 것"). JSON이 이미 정수로 적은 값만 받는다. 문자열 "1", true,
# false, 1.5, 1.0, 1e2, null은 검증 실패이며, 형 변환으로 받아들이지 않는다(Pydantic의 엄격한
# 정수). PathInt와 다르다. PathInt는 주소의 글자를 정수로 읽고, BodyInt는 글자를 읽지 않는다.
# 범위의 제약은 두지 않는다. 0, 음수, 32비트나 64비트를 넘는 수도 정수이며, 없는 챕터의 번호는
# 400이 아니라 404이고 그것을 가리는 곳은 service다(ADR-072). OpenAPI 문서에서는 minimum과
# maximum이 없는 정수다.
BodyInt = Annotated[int, Field(strict=True)]


class Sentence(BaseModel):
    """챕터 본문의 문장 하나. idx는 책 전체의 문장 인덱스다(docs/API.md 4.6절)."""

    idx: int
    text: str


class Paragraph(BaseModel):
    """챕터 본문의 문단 하나. paragraph_idx는 챕터 안에서 0부터 센다(docs/API.md 4.6절)."""

    paragraph_idx: int
    sentences: list[Sentence]
