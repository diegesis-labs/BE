"""스트리밍 서비스의 등록표 (docs/ARCHITECTURE.md 8절, ADR-068, ADR-075).

가운데의 코드(묶음 검증, 책 저장소, 응답 변환, 위치 알림, 선곡 기록)는 지정 곡을 서비스와 곡 ID의
쌍(app/core/ports.py의 StreamingTrackRef)으로만 다룬다. 서비스마다의 필드 이름과 곡 ID의 형식은 이
모듈의 표 STREAMING_SERVICES에만 적으며, 가운데의 코드는 아래의 함수로 쌍과 필드를 서로 바꾼다.
필드 이름 하나(spotify_track_id)가 묶음의 언급된 곡, 저장된 JSON의 키, 응답의 필드, 선곡 기록의 열
이름으로 똑같이 쓰인다. 이 모듈이 지키는 것은 다음과 같다.

- 표는 부를 때마다 읽는다. 네 함수는 불릴 때마다 모듈의 변수 STREAMING_SERVICES를 읽으며, 표에서
  만든 값(필드 이름의 목록, 서비스에서 줄로 가는 사전 등)을 모듈의 다른 변수나 기본 인자, 캐시에
  담아 두지 않는다. 그래서 표에 한 줄을 더하면 코드를 고치지 않아도 그 서비스의 필드를 읽고 낸다.
  테스트는 이 변수를 바꿔 끼워 가짜 서비스의 줄을 더했다가 되돌린다.
- 다른 모듈은 표의 변수를 직접 가져가지 않는다. `from app.core.streaming import
  STREAMING_SERVICES`로 가져가면 가져간 때의 표가 굳는다. 함수(streaming_services,
  streaming_fields, read_refs, fields_from_refs)를 부른다.
- 곡 ID의 형식은 문자열 전체가 맞아야 한다. 정규식은 fullmatch로만 견준다. match와 `$`로 견주면 끝에
  줄바꿈이 붙은 값을 받아 준다.
- 받은 값을 고쳐 받지 않는다. 앞뒤 공백을 떼거나, 곡의 주소나 URI에서 ID를 잘라 내거나, 대소문자를
  바꾸지 않는다(ADR-068). 형식에 맞는 값은 쌍과 필드를 오가도 글자 하나 달라지지 않는다.
- 네 함수는 순수 함수다. 데이터베이스, 파일, 네트워크, 시각, 난수, 설정을 쓰지 않으며, 스트리밍
  서비스에 요청하지 않는다. 백엔드는 곡 ID의 형식만 검사한다(ADR-068).
- 서비스의 이름(StreamingService)은 타입 검사에만 쓰는 Literal이다. 실행할 때에는 표에 있는 이름이면
  쌍의 서비스로 받는다.

서비스를 더할 때 고칠 곳은 이 표의 한 줄과 StreamingService, 응답 형식과 테이블의
선언뿐이다(ADR-075). 서비스마다의 클래스나 공통 상위 타입은 두지 않는다. 서비스마다 다른 것은
동작이 아니라 필드 이름과 곡 ID의 형식이라는 데이터뿐이기 때문이다.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from app.core.ports import StreamingService, StreamingTrackRef


@dataclass(frozen=True)
class StreamingServiceEntry:
    """등록표의 한 줄. 스트리밍 서비스 하나의 이름, 필드 이름, 곡 ID의 형식이다.

    service는 서비스의 이름이다. 타입은 str이며, 실행할 때에는 표에 있는 이름이면 쌍의 서비스로
    받는다. field는 묶음의 언급된 곡, 저장된 JSON, 응답, 선곡 기록의 열이 함께 쓰는 필드 이름이다.
    track_id_pattern은 곡 ID의 형식이며, 문자열 전체가 맞아야 한다(fullmatch로만 견준다).
    """

    service: str
    field: str
    track_id_pattern: re.Pattern[str]


# 등록표. 서비스마다 한 줄이며, 줄의 순서가 쌍의 순서이자 필드의 순서다. Spotify 트랙 ID는 영문
# 대소문자와 숫자로 된 22자다(ADR-068). 정규식에 `^`와 `$`를 적지 않고 fullmatch로 견준다.
STREAMING_SERVICES: tuple[StreamingServiceEntry, ...] = (
    StreamingServiceEntry(
        service="spotify",
        field="spotify_track_id",
        track_id_pattern=re.compile(r"[0-9A-Za-z]{22}"),
    ),
)


def streaming_services() -> tuple[StreamingServiceEntry, ...]:
    """등록표의 줄. 부를 때마다 모듈의 변수를 읽는다."""
    return STREAMING_SERVICES


def streaming_fields() -> tuple[str, ...]:
    """등록표의 필드 이름. 표의 순서다."""
    return tuple(entry.field for entry in streaming_services())


@dataclass(frozen=True)
class ReadRefs:
    """항목 하나에서 읽은 것.

    refs는 형식에 맞는 값에서 만든 쌍이고, invalid_fields는 값이 형식에 맞지 않는 필드의 이름이다.
    둘 다 표의 순서다.
    """

    refs: tuple[StreamingTrackRef, ...]
    invalid_fields: tuple[str, ...]


def read_refs(item: Mapping[str, object]) -> ReadRefs:
    """묶음이나 저장된 JSON의 항목 하나에서 표에 있는 필드를 읽어 쌍으로 바꾼다.

    표의 줄을 순서대로 돌며 그 줄의 필드를 읽는다. 키가 없거나 값이 None이면 그 서비스의 쌍이
    없으며, 오류가 아니다. 값이 문자열이고 문자열 전체가 형식과 맞으면 받은 글자 그대로 쌍을
    만든다. 그 밖의 값(문자열이 아닌 값, 빈 문자열, 형식이 틀린 문자열)이면 그 필드를
    invalid_fields에 담고 쌍은 만들지 않는다. 표에 없는 키는 보지 않고, 예외를 던지지 않으며,
    item을 바꾸지 않는다.
    """
    refs: list[StreamingTrackRef] = []
    invalid_fields: list[str] = []
    for entry in streaming_services():
        value = item.get(entry.field)
        if value is None:
            continue
        if isinstance(value, str) and entry.track_id_pattern.fullmatch(value) is not None:
            # 서비스의 이름은 타입 검사에만 쓰는 Literal이다. 실행할 때에는 표에 적힌 이름을 그대로
            # 담는다(ADR-075).
            service = cast(StreamingService, entry.service)
            refs.append(StreamingTrackRef(service=service, track_id=value))
        else:
            invalid_fields.append(entry.field)
    return ReadRefs(refs=tuple(refs), invalid_fields=tuple(invalid_fields))


def fields_from_refs(refs: Sequence[StreamingTrackRef]) -> dict[str, str | None]:
    """쌍의 목록을 표의 모든 필드를 키로 가지는 사전으로 바꾼다. 키의 순서는 표의 순서다.

    그 서비스의 쌍이 있으면 그 곡 ID를, 없으면 None을 담는다. 값이 없다고 키를 빼지 않는다. 표에
    없는 서비스의 쌍은 담지 않으며 예외도 던지지 않는다.
    """
    return {
        entry.field: next((ref.track_id for ref in refs if ref.service == entry.service), None)
        for entry in streaming_services()
    }
