"""책 묶음의 검증이 언급된 곡의 스트리밍 서비스 곡 ID를 읽는지 보는 테스트.

TC-6.1.2 ~ TC-6.1.6, TC-6.1.11을 옮겼다(AI_CONTRACT.md 4.3절, ADR-044, ADR-068, ADR-075). 검증은
scenes.jsonl의 mentioned_tracks 항목에서 등록표(app/core/streaming.py)에 있는 필드를 형식대로
검사하고, 맞는 값을 언급된 곡(MentionedTrack)의 쌍(refs)으로 담는다.

묶음은 tests/support/bundles.py의 normal_bundle()(Epic 3의 testcase.md가 정의한 "정상 책 묶음")에서
scenes.jsonl의 mentioned_tracks만 바꿔 to_read_bundle()로 넘긴다. zip과 데이터베이스를 쓰지 않는다.
묶음을 바꾸는 도우미와 판정의 도우미는 tests/admin/test_validation.py의 것을 쓴다.

- 곡 ID는 tests/support/streaming.py의 ID1과 ID2, 그리고 그 둘을 고쳐 만든 틀린 값만 쓴다(D-68).
- "오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다
  (testcase.md 머리).
- reason은 글자 그대로 견주지 않고, 필드 이름이 들어 있는지만 본다.
- 가짜 서비스(TC-6.1.11)는 add_fake_service로 등록표의 변수를 바꿔 끼워 더하며, 모듈을 다시
  불러오지 않는다. 검증이 표를 부를 때마다 읽는지를 보기 위해서다.
"""

import copy
from collections import Counter
from typing import Any

import pytest

from app.admin.validation import IgnoredField
from app.core.ports import MentionedTrack, StreamingTrackRef
from tests.admin.test_validation import (
    SCENES,
    VALIDATION_PATH,
    assert_passes,
    assert_single_error,
    changed,
    error_keys,
    put_field,
    scene_of,
    validate,
    validate_draft,
)
from tests.support.bundles import BundleDraft, normal_book_to_store, normal_bundle, to_read_bundle
from tests.support.streaming import ID1, ID2, add_fake_service, fake_ref

FIELD = "spotify_track_id"
FAKE_FIELD = "fake_track_id"


def with_tracks(line_no: int, tracks: list[dict[str, Any]]) -> BundleDraft:
    """정상 책 묶음에서 scenes.jsonl의 line_no번째 줄의 mentioned_tracks만 tracks로 바꾼 초안."""
    return changed(put_field("scenes", line_no, "mentioned_tracks", tracks))


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# --- TC-6.1.2 곡 ID가 있는 곡과 없는 곡 ---------------------------------------------------


def test_track_id_becomes_a_ref_and_is_not_an_ignored_field() -> None:
    """TC-6.1.2: 오류가 없고, 첫 곡의 쌍은 (spotify, ID1) 하나, 둘째 곡의 쌍은 없다.

    이 필드는 무시한 필드로 알리지 않는다. ignored_fields를 통째로 견주므로, 쌍을 담으면서 무시한
    필드로도 알리는 구현도 걸러진다.
    """
    result = validate_draft(
        with_tracks(
            2,
            [
                {"title": "Song A", "artist": "Artist A", FIELD: ID1},
                {"title": "Song B"},
            ],
        )
    )

    book = assert_passes(result)
    assert scene_of(book, "s2").mentioned_tracks == (
        MentionedTrack("Song A", "Artist A", refs=(spotify(ID1),)),
        MentionedTrack("Song B", None, refs=()),
    )
    assert result.ignored_fields == ()


# --- TC-6.1.3 형식이 틀린 곡 ID ------------------------------------------------------------

TRACK_URL = f"https://open.spotify.com/track/{ID1}"
SHORT_ID = ID1[:-1]
LONG_ID = ID1 + "Z"
HYPHEN_ID = ID1[:5] + "-" + ID1[6:]
UNDERSCORE_ID = ID1[:5] + "_" + ID1[6:]

WRONG_TRACK_IDS = [
    pytest.param(TRACK_URL, id="track-url"),
    pytest.param(TRACK_URL + "?si=1a2b", id="track-url-with-si"),
    pytest.param(f"spotify:track:{ID1}", id="spotify-uri"),
    pytest.param(SHORT_ID, id="21-chars"),
    pytest.param(LONG_ID, id="23-chars"),
    pytest.param(HYPHEN_ID, id="22-chars-with-hyphen"),
    pytest.param(UNDERSCORE_ID, id="22-chars-with-underscore"),
    pytest.param("", id="empty-string"),
    pytest.param(" " + ID1, id="leading-space"),
    pytest.param(ID1 + " ", id="trailing-space"),
    pytest.param(ID1 + "\t", id="trailing-tab"),
    pytest.param(ID1 + "\n", id="trailing-newline"),
    pytest.param(123, id="integer"),
    pytest.param(True, id="true"),
    pytest.param([ID1], id="list"),
    pytest.param({"id": ID1}, id="object"),
]


def test_wrong_track_ids_are_built_as_described() -> None:
    """틀린 값이 testcase.md에 적힌 모양인지 본다. 길이만 보는 검증을 걸러 내려면 `-`와 `_`를 넣은
    값이 22자여야 한다."""
    assert len(ID1) == 22
    assert len(SHORT_ID) == 21
    assert len(LONG_ID) == 23
    assert len(HYPHEN_ID) == 22 and "-" in HYPHEN_ID
    assert len(UNDERSCORE_ID) == 22 and "_" in UNDERSCORE_ID


@pytest.mark.parametrize("value", WRONG_TRACK_IDS)
def test_track_id_out_of_the_format_is_one_error_on_that_scene_line(value: object) -> None:
    """TC-6.1.3: scenes.jsonl의 그 장면의 줄을 가리키는 오류 하나이고 reason에 필드 이름이 있다.

    주소에서 ID를 잘라 받거나, 공백을 떼고 받거나, 끝의 줄바꿈을 받아 주거나, 문자열이 아닌 값을
    "ID 없음"으로 넘기면 오류가 없어 걸러진다. 값 하나에 오류를 둘 내도 걸러진다.
    """
    result = validate_draft(
        with_tracks(2, [{"title": "Song A", "artist": "Artist A", FIELD: value}])
    )

    error = assert_single_error(result, SCENES, 2)
    assert FIELD in error.reason


# --- TC-6.1.4 적지 않은 것, null, 같은 ID ---------------------------------------------------


def test_missing_and_null_ids_have_no_ref_and_repeated_ids_are_kept_in_order() -> None:
    """TC-6.1.4: 오류가 없고, 곡이 적힌 순서와 수 그대로 넷이다.

    앞의 두 곡(적지 않은 곡, null로 적은 곡)은 쌍이 없고 뒤의 두 곡은 쌍이 (spotify, ID1)이다. 같은
    ID의 곡을 하나로 줄이는 일은 검증이 하지 않는다.
    """
    result = validate_draft(
        with_tracks(
            2,
            [
                {"title": "Song A", "artist": "Artist A"},
                {"title": "Song B", "artist": None, FIELD: None},
                {"title": "Song C", "artist": "Artist C", FIELD: ID1},
                {"title": "Song D", FIELD: ID1},
            ],
        )
    )

    book = assert_passes(result)
    assert scene_of(book, "s2").mentioned_tracks == (
        MentionedTrack("Song A", "Artist A", refs=()),
        MentionedTrack("Song B", None, refs=()),
        MentionedTrack("Song C", "Artist C", refs=(spotify(ID1),)),
        MentionedTrack("Song D", None, refs=(spotify(ID1),)),
    )
    assert result.ignored_fields == ()


# --- TC-6.1.5 오류를 모두 모은다 --------------------------------------------------------------


def test_track_id_errors_on_every_line_are_all_returned() -> None:
    """TC-6.1.5: 오류는 첫째 줄과 둘째 줄을 가리키는 것뿐이고, 줄마다 둘이다.

    첫째 줄은 곡마다 곡 ID의 오류 하나씩, 둘째 줄은 곡 ID의 오류 하나와 title의 오류 하나다. 셋째
    줄에는 오류가 없다. 오류가 있어도 무시한 필드는 모은다.
    """
    draft = changed(
        put_field(
            "scenes",
            1,
            "mentioned_tracks",
            [
                {"title": "Song A", FIELD: SHORT_ID},
                {"title": "Song B", FIELD: f"spotify:track:{ID1}"},
            ],
        ),
        put_field(
            "scenes",
            2,
            "mentioned_tracks",
            [
                {"title": "Song C", FIELD: ID1 + "\n"},
                {"artist": "Artist D"},
            ],
        ),
        put_field(
            "scenes",
            3,
            "mentioned_tracks",
            [{"title": "Song E", FIELD: ID2, "composer": "Composer E"}],
        ),
    )

    result = validate_draft(draft)

    assert Counter(error_keys(result)) == Counter({(SCENES, 1): 2, (SCENES, 2): 2}), result.errors
    first_line = [error.reason for error in result.errors if error.line_no == 1]
    assert all(FIELD in reason for reason in first_line), first_line
    second_line = [error.reason for error in result.errors if error.line_no == 2]
    assert len([reason for reason in second_line if FIELD in reason]) == 1, second_line
    assert len([r for r in second_line if "title" in r and FIELD not in r]) == 1, second_line
    assert result.book is None
    assert IgnoredField(file=SCENES, field="mentioned_tracks.composer") in result.ignored_fields


# --- TC-6.1.6 곡 ID가 없는 묶음은 전과 같다 ---------------------------------------------------


def test_normal_bundle_without_track_ids_is_validated_as_before() -> None:
    """TC-6.1.6: 오류가 없고 무시한 필드가 없으며, 저장할 책이 정상 책 묶음의 책과 같다.

    받는 규격 버전 번호는 1 그대로이고, 묶음의 schema_version_no도 1이다.
    """
    draft = normal_bundle()
    assert draft.manifest["schema_version_no"] == 1

    result = validate_draft(draft, accepted=1)

    assert result.errors == ()
    assert result.ignored_fields == ()
    assert result.book == normal_book_to_store()


def test_tracks_without_track_ids_have_no_refs_and_no_ignored_fields() -> None:
    """TC-6.1.6: ID 없는 곡 둘은 오류가 없고, 무시한 필드가 없으며, 두 곡 모두 쌍이 없다."""
    draft = with_tracks(2, [{"title": "Song A", "artist": "Artist A"}, {"title": "Song B"}])
    assert draft.manifest["schema_version_no"] == 1

    result = validate_draft(draft, accepted=1)

    book = assert_passes(result)
    assert result.ignored_fields == ()
    tracks = scene_of(book, "s2").mentioned_tracks
    assert tracks == (
        MentionedTrack("Song A", "Artist A", refs=()),
        MentionedTrack("Song B", None, refs=()),
    )
    assert [track.refs for track in tracks] == [(), ()]


def test_unknown_key_of_a_track_is_still_an_ignored_field() -> None:
    """TC-6.1.6: 한 곡에 모르는 키 composer만 더하면 오류가 없고, 무시한 필드가 그것 하나다.

    곡의 항목에서 모든 키를 받아들이는 구현은 무시한 필드가 비어 걸러진다.
    """
    draft = with_tracks(
        2,
        [{"title": "Song A", "artist": "Artist A", "composer": "Composer A"}, {"title": "Song B"}],
    )
    assert draft.manifest["schema_version_no"] == 1

    result = validate_draft(draft, accepted=1)

    assert_passes(result)
    assert result.ignored_fields == (
        IgnoredField(file="scenes.jsonl", field="mentioned_tracks.composer"),
    )


# --- TC-6.1.11 등록표에 더한 서비스 -----------------------------------------------------------


def test_a_service_added_to_the_registry_is_read_without_changing_the_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-6.1.11: 표에 가짜 서비스를 더하면 그 필드를 받고, 표를 되돌리면 무시한 필드가 된다.

    항목의 키는 가짜 서비스를 앞에 적지만, 쌍은 등록표의 순서(spotify, fake)다. 검증이 필드 이름을
    직접 읽거나, 표를 모듈을 불러올 때 복사해 두면 가짜 서비스의 필드를 놓치거나 무시한 필드로
    알려 걸러진다.
    """
    first = with_tracks(
        2, [{"title": "Song A", "artist": "Artist A", FAKE_FIELD: "f123", FIELD: ID1}]
    )
    second = with_tracks(
        2, [{"title": "Song A", "artist": "Artist A", FAKE_FIELD: "x", FIELD: ID1}]
    )

    with monkeypatch.context() as patch:
        add_fake_service(patch)

        added = validate_draft(first)
        book = assert_passes(added)
        assert scene_of(book, "s2").mentioned_tracks == (
            MentionedTrack("Song A", "Artist A", refs=(spotify(ID1), fake_ref("f123"))),
        )
        assert added.ignored_fields == ()

        wrong = validate_draft(second)
        error = assert_single_error(wrong, SCENES, 2)
        assert FAKE_FIELD in error.reason

    restored = validate_draft(first)
    book = assert_passes(restored)
    assert restored.ignored_fields == (
        IgnoredField(file="scenes.jsonl", field="mentioned_tracks.fake_track_id"),
    )
    assert scene_of(book, "s2").mentioned_tracks == (
        MentionedTrack("Song A", "Artist A", refs=(spotify(ID1),)),
    )


# --- 지키는 것 ---------------------------------------------------------------------------------


def test_validation_does_not_name_the_service() -> None:
    """검증은 서비스의 이름을 모른다. 필드 이름과 형식은 등록표에만 있다(ADR-075).

    대소문자를 가리지 않고, 주석과 독스트링까지 본다.
    """
    assert "spotify" not in VALIDATION_PATH.read_text(encoding="utf-8").lower()


def test_validation_does_not_change_the_bundle_it_was_given() -> None:
    """곡 ID가 든 묶음을 검증한 뒤에도 넘긴 ReadBundle의 줄이 그대로다(깊은 복사와 견준다)."""
    bundle = to_read_bundle(
        changed(
            put_field(
                "scenes",
                1,
                "mentioned_tracks",
                [{"title": "Song A", FIELD: ID1}, {"title": "Song B", FIELD: " " + ID2}],
            ),
            put_field("scenes", 2, "mentioned_tracks", [{"title": "Song C", FIELD: ID2}]),
        )
    )
    before = copy.deepcopy(bundle)

    validate(bundle)

    assert bundle == before
