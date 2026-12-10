"""스트리밍 서비스의 등록표 (docs/ARCHITECTURE.md 8절, ADR-075). 아직 선언만 있다."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.core.ports import StreamingTrackRef


@dataclass(frozen=True)
class StreamingServiceEntry:
    """등록표의 한 줄."""

    service: str
    field: str
    track_id_pattern: re.Pattern[str]


STREAMING_SERVICES: tuple[StreamingServiceEntry, ...] = ()


def streaming_services() -> tuple[StreamingServiceEntry, ...]:
    raise NotImplementedError


def streaming_fields() -> tuple[str, ...]:
    raise NotImplementedError


@dataclass(frozen=True)
class ReadRefs:
    """항목에서 읽은 쌍과 형식에 맞지 않는 필드."""

    refs: tuple[StreamingTrackRef, ...]
    invalid_fields: tuple[str, ...]


def read_refs(item: Mapping[str, object]) -> ReadRefs:
    raise NotImplementedError


def fields_from_refs(refs: Sequence[StreamingTrackRef]) -> dict[str, str | None]:
    raise NotImplementedError
