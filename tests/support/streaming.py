"""Epic 6의 테스트가 함께 쓰는 스트리밍 서비스의 값과 가짜 서비스.

값과 가짜 서비스의 뜻은 docs/backlog/epic-6/testcase.md의 머리에 있다.

ID1과 ID2는 형태만 맞는 Spotify 트랙 ID이며 실제 곡의 ID가 아니다. 테스트는 Spotify 트랙 ID를
지어내지 않고 이 둘만 쓰며, 형식이 틀린 값은 이 둘을 고쳐서 만든다(D-68).

가짜 서비스는 테스트가 등록표(app/core/streaming.py)에 잠시 더하는 한 줄이다. 표에 줄을 더하면
코드를 고치지 않아도 그 서비스의 필드를 읽고 내는지 보려고 쓴다(ADR-075). 도우미가 지키는 약속은
tests/support/test_streaming.py가 본다.
"""

import re
from typing import cast

import pytest

from app.core import streaming
from app.core.ports import StreamingService, StreamingTrackRef
from app.core.streaming import StreamingServiceEntry

ID1 = "0aB1cD2eF3gH4iJ5kL6mN7"  # testcase.md의 ID1
ID2 = "7nM6lK5jI4hG3fE2dC1bA0"  # testcase.md의 ID2

# 서비스 fake, 필드 fake_track_id, 형식 ^f[0-9]{3}$. 형식은 등록표처럼 fullmatch로 견준다.
FAKE_SERVICE = StreamingServiceEntry(
    service="fake",
    field="fake_track_id",
    track_id_pattern=re.compile(r"f[0-9]{3}"),
)


def add_fake_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """등록표를 "지금의 표 뒤에 FAKE_SERVICE를 붙인 새 튜플"로 바꾼다.

    monkeypatch로 바꾸므로 테스트가 끝나면 되돌려진다. 테스트 안에서 monkeypatch.undo()나
    monkeypatch.context()로 먼저 되돌릴 수도 있다. 원래의 튜플은 고치지 않는다.
    """
    monkeypatch.setattr(
        streaming, "STREAMING_SERVICES", (*streaming.STREAMING_SERVICES, FAKE_SERVICE)
    )


def fake_ref(track_id: str) -> StreamingTrackRef:
    """가짜 서비스의 쌍.

    StreamingTrackRef.service의 타입은 Literal이라 "fake"를 그대로 넣으면 타입 검사에 걸린다. 실행할
    때에는 표에 있는 이름이면 쌍의 서비스로 받으므로, cast를 이 함수 한 곳에만 둔다.
    """
    service = cast(StreamingService, FAKE_SERVICE.service)
    return StreamingTrackRef(service=service, track_id=track_id)
