"""스트리밍 서비스의 테스트 도우미(tests/support/streaming.py)가 지키는 약속.

도우미가 표를 되돌리지 않으면 가짜 서비스가 다른 테스트에 남고, ID1과 ID2가 실제 표의 형식에 맞지
않으면 그 값을 쓰는 케이스가 형식 오류의 길만 보게 된다.
"""

import pytest

from app.core import streaming
from app.core.ports import StreamingTrackRef
from app.core.streaming import ReadRefs, read_refs, streaming_services
from tests.support.streaming import FAKE_SERVICE, ID1, ID2, add_fake_service, fake_ref


def test_add_fake_service_appends_the_fake_row_and_keeps_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = streaming_services()
    original = streaming.STREAMING_SERVICES

    add_fake_service(monkeypatch)
    after = streaming_services()

    assert after[:-1] == before
    assert after[-1] is FAKE_SERVICE
    assert len(after) == len(before) + 1
    # 원래의 튜플은 그대로다.
    assert streaming.STREAMING_SERVICES is not original
    assert FAKE_SERVICE not in original


def test_undo_restores_the_same_table_object(monkeypatch: pytest.MonkeyPatch) -> None:
    original = streaming.STREAMING_SERVICES

    add_fake_service(monkeypatch)
    monkeypatch.undo()

    assert streaming.STREAMING_SERVICES is original
    assert streaming_services() is original


def test_context_restores_the_same_table_object() -> None:
    original = streaming.STREAMING_SERVICES

    with pytest.MonkeyPatch.context() as patch:
        add_fake_service(patch)
        assert streaming_services()[-1] is FAKE_SERVICE

    assert streaming.STREAMING_SERVICES is original


def test_fake_service_is_the_row_named_in_testcase() -> None:
    assert (FAKE_SERVICE.service, FAKE_SERVICE.field) == ("fake", "fake_track_id")
    assert FAKE_SERVICE.track_id_pattern.fullmatch("f123") is not None
    for value in ("f12", "f1234", "x123", "F123", "f123\n", " f123", ""):
        assert FAKE_SERVICE.track_id_pattern.fullmatch(value) is None, value


def test_fake_ref_is_a_ref_of_the_fake_service() -> None:
    ref = fake_ref("f123")

    assert isinstance(ref, StreamingTrackRef)
    assert (ref.service, ref.track_id) == ("fake", "f123")


def test_ids_differ_and_match_the_real_table() -> None:
    assert ID1 != ID2
    for value in (ID1, ID2):
        assert read_refs({"spotify_track_id": value}) == ReadRefs(
            refs=(StreamingTrackRef("spotify", value),), invalid_fields=()
        )
