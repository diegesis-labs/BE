"""음악 묶음을 검증하는 순수 로직의 테스트: 구간, 벡터 파일, 정규화, 무시한 필드.

TC-5.3.3(import), TC-5.3.4(전부), TC-5.3.8 ~ TC-5.3.12, TC-5.3.14, TC-5.3.16(구간의 문자열),
TC-5.3.17을 옮겼다(ADR-041, ADR-044, ADR-045, ADR-050, ADR-060, ADR-061, ADR-065, ADR-066). 종류와
버전, manifest.json, tracks.jsonl, 음원 파일 이름은 tests/admin/test_music_validation.py가 보며,
묶음을 바꾸는 도우미와 판정의 도우미도 그 파일의 것을 쓴다.

- "오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다
  (testcase.md 머리). 따라 나오는 오류가 없다는 것도 이것으로 함께 본다.
- 벡터 파일의 오류는 file이 그 벡터 파일이고 line_no가 없으며, reason에 문제가 된 구간의 ID가 있다.
- reason은 글자 그대로 견주지 않고, 표에 적힌 필드 이름이나 값이 들어 있는지만 본다.
- 벡터는 tests/support/bundles.py의 unit_vector()로 만든다. 그 값은 32비트 실수로 반올림한 값이라
  길이가 1과 1e-6 안에서 같고, 정규화의 경계(0.001)에서 멀다.
"""

import copy
import dataclasses
import json
import math
import os
import socket
import subprocess
import sys
from array import array
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from app.adapters.bundle import ZipBundleReader
from app.admin.music_validation import MusicValidation
from app.admin.validation_common import GEMS_DIMENSIONS, IgnoredField, NormalizedEmbeddings
from app.core.ports import EmbeddingModelInfo, LoadedTrack, ReadBundle, SegmentToStore, TrackToStore
from tests.admin.test_music_validation import (
    MANIFEST,
    MUQ_VECTORS,
    MUSIC_VALIDATION_PATH,
    NORMAL_TRACK_VALUES,
    REPO_ROOT,
    SEGMENTS,
    TRACKS,
    UNSTORABLE_CHARACTERS,
    Mutation,
    assert_passes,
    assert_single_error,
    changed,
    clear_vectors,
    combine,
    drop_field,
    error_keys,
    errors_on,
    put,
    put_field,
    replace_line,
    set_lines,
    track_of,
    track_values,
    validate,
    validate_draft,
)
from tests.admin.test_validation import (
    Forbidden,
    forbid_files_clock_and_randomness,
    without_file,
    without_lines,
)
from tests.admin.test_validation_common import (
    COMMON_PATH,
    SHARED_RULE_CONSTANTS,
    SHARED_RULE_FUNCTIONS,
    UNSTORABLE_PATTERN_PIECES,
    VALIDATION_PATH,
    code_strings,
    defined_names,
)
from tests.admin.test_validation_vectors import (
    VectorEdit,
    cosine,
    leaves,
    length_of,
    scaled,
    value_at,
    without_vector_file,
)
from tests.support.bundles import unit_vector
from tests.support.imports import imported_modules
from tests.support.music import normal_tracks
from tests.support.music_bundles import (
    MusicBundleDraft,
    music_to_read_bundle,
    music_to_zip_bytes,
    normal_music_bundle,
    segment_vector_file_name,
)

TWO_MODELS = (("muq-mulan", 512), ("test-random", 512))
RANDOM_VECTORS = segment_vector_file_name("test-random")
# 실제 어댑터로 묶음을 읽는 테스트에서 쓰는 넉넉한 푼 크기의 상한.
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024


# --- 벡터 파일을 바꾸는 도우미 -----------------------------------------------------------


def _row_position(draft: MusicBundleDraft, file: str, row_id: Any) -> int:
    [position] = [n for n, (each, _) in enumerate(draft.vectors[file]) if each == row_id]
    return position


def edit_vector(segment_id: str, edit: VectorEdit, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 segment_id의 행의 값을 edit(값)으로 바꾼다."""

    def mutate(draft: MusicBundleDraft) -> None:
        rows = draft.vectors[file]
        position = _row_position(draft, file, segment_id)
        rows[position] = (segment_id, edit(list(rows[position][1])))

    return mutate


def null_vector(segment_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 segment_id의 행의 값을 null로 바꾼다. 어댑터는 그 행을 embedding=None으로 넘긴다."""

    def mutate(draft: MusicBundleDraft) -> None:
        rows: list[Any] = draft.vectors[file]
        rows[_row_position(draft, file, segment_id)] = (segment_id, None)

    return mutate


def set_row_id(segment_id: str, new_id: Any, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 segment_id의 행의 id를 new_id로 바꾼다."""

    def mutate(draft: MusicBundleDraft) -> None:
        rows = draft.vectors[file]
        position = _row_position(draft, file, segment_id)
        rows[position] = (new_id, rows[position][1])

    return mutate


def remove_row(segment_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    def mutate(draft: MusicBundleDraft) -> None:
        del draft.vectors[file][_row_position(draft, file, segment_id)]

    return mutate


def add_row(row_id: Any, values: list[Any], *, file: str = MUQ_VECTORS) -> Mutation:
    def mutate(draft: MusicBundleDraft) -> None:
        draft.vectors[file].append((row_id, copy.deepcopy(values)))

    return mutate


def repeat_row(segment_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 segment_id의 행을 하나 더 넣는다. 값도 같다."""

    def mutate(draft: MusicBundleDraft) -> None:
        rows = draft.vectors[file]
        rows.append(copy.deepcopy(rows[_row_position(draft, file, segment_id)]))

    return mutate


def changed_two_models(*mutations: Mutation) -> MusicBundleDraft:
    """두 모델(muq-mulan, test-random)을 담은 정상 묶음에 mutations를 차례로 적용한 초안."""
    draft = normal_music_bundle(models=TWO_MODELS)
    for mutate in mutations:
        mutate(draft)
    return draft


# --- 결과를 읽는 도우미 ------------------------------------------------------------------


def segment_of(tracks: Sequence[TrackToStore], segment_id: str) -> SegmentToStore:
    [segment] = [
        segment
        for track in tracks
        for segment in track.segments
        if segment.external_id == segment_id
    ]
    return segment


def segment_ids(tracks: Sequence[TrackToStore]) -> list[list[str]]:
    """곡마다 구간 ID의 목록. 곡의 순서와 곡 안의 구간의 순서 그대로다."""
    return [[segment.external_id for segment in track.segments] for track in tracks]


def labels_of(segment: SegmentToStore) -> tuple[Any, ...]:
    return (segment.valence, segment.arousal, segment.tags, segment.gems)


# --- TC-5.3.4 정상 묶음 -----------------------------------------------------------------


def test_normal_bundle_becomes_exactly_the_expected_tracks() -> None:
    """TC-5.3.4: 오류, 무시한 필드, 정규화한 벡터가 모두 없다.

    결과의 곡은 tests/support/music.py의 normal_tracks()와 같다. track_a의 구간은 a1과 a2, track_b는
    b1, track_c는 없으며, 구간의 범위, 평가 라벨, 벡터가 묶음의 값과 같다.
    """
    draft = normal_music_bundle()

    result = validate_draft(draft)

    tracks = assert_passes(result)
    assert result.ignored_fields == ()
    assert result.normalized_embeddings == ()
    assert tracks == normal_tracks()
    assert segment_ids(tracks) == [["a1", "a2"], ["b1"], []]
    assert [
        (segment.external_id, segment.start_ms, segment.end_ms)
        for track in tracks
        for segment in track.segments
    ] == [("a1", 0, 40000), ("a2", 40000, 95000), ("b1", 10000, 70000)]
    assert labels_of(segment_of(tracks, "a2")) == (0.25, -0.5, ("calm", "soft"), ("peacefulness",))
    assert labels_of(segment_of(tracks, "a1")) == (None, None, None, None)
    assert labels_of(segment_of(tracks, "b1")) == (None, None, None, None)
    received = dict(draft.vectors[MUQ_VECTORS])
    for track in tracks:
        for segment in track.segments:
            assert list(segment.embeddings) == ["muq-mulan"]
            assert list(segment.embeddings["muq-mulan"]) == received[segment.external_id]


def test_each_segment_carries_the_vector_of_every_model() -> None:
    """모델 두 개를 담은 묶음이면 구간마다 두 모델의 벡터가 묶음의 값 그대로 있다."""
    draft = normal_music_bundle(models=TWO_MODELS)

    tracks = assert_passes(validate_draft(draft))

    for name, _ in TWO_MODELS:
        received = dict(draft.vectors[segment_vector_file_name(name)])
        for track in tracks:
            for segment in track.segments:
                assert list(segment.embeddings[name]) == received[segment.external_id]
    assert all(
        set(segment.embeddings) == {"muq-mulan", "test-random"}
        for track in tracks
        for segment in track.segments
    )


def test_integer_vector_values_are_accepted_as_real_numbers() -> None:
    """벡터의 정수 값은 실수로 받는다."""
    integers = [1] + [0] * 511

    tracks = assert_passes(validate_draft(changed(edit_vector("a2", lambda _: integers))))

    assert list(segment_of(tracks, "a2").embeddings["muq-mulan"]) == integers


# --- TC-5.3.8 segments.jsonl의 경우 -----------------------------------------------------

LATIN_200 = "a" * 200
LATIN_201 = "a" * 201
HANGUL_201_BYTES = "가" * 67  # UTF-8로 한 글자가 3바이트다.

# (바꾼 곳, 오류가 나는 줄, reason에 들어 있어야 하는 것). 표의 "n번째 줄의 오류" 행을 모두 옮겼다.
# 한 칸에 /로 나뉜 경우는 각각 한 케이스다. 표가 "벡터 파일을 가리키는 오류는 세지 않습니다"라고
# 적은 행도 오류 하나로 판정한다. 벡터 파일의 오류가 따라 나오지 않는다는 것까지 본다.
# "표에 없는 경우"라고 적은 것은 틀린 구현을 걸러 내려고 더한 케이스다.
SEGMENT_LINE_ERROR_CASES = [
    pytest.param(put_field("segments", 2, "id", "a1"), 2, "a1", id="id-repeated"),
    pytest.param(put_field("segments", 3, "id", "a1"), 3, "a1", id="id-repeated-across-tracks"),
    pytest.param(drop_field("segments", 2, "id"), 2, "id", id="id-missing"),
    pytest.param(put_field("segments", 2, "id", 7), 2, "id", id="id-number"),
    pytest.param(
        combine(put_field("segments", 1, "id", LATIN_201), set_row_id("a1", LATIN_201)),
        1,
        "200",
        id="id-201-latin",
    ),
    pytest.param(
        combine(
            put_field("segments", 1, "id", HANGUL_201_BYTES), set_row_id("a1", HANGUL_201_BYTES)
        ),
        1,
        "200",
        id="id-201-bytes-hangul",
    ),
    pytest.param(drop_field("segments", 3, "track_id"), 3, "track_id", id="track-id-missing"),
    pytest.param(
        put_field("segments", 3, "track_id", "ghost_track"), 3, "ghost_track", id="track-id-ghost"
    ),
    pytest.param(put_field("segments", 1, "start_ms", -1), 1, "start_ms", id="start--1"),
    pytest.param(put_field("segments", 1, "start_ms", "0"), 1, "start_ms", id="start-string"),
    pytest.param(put_field("segments", 1, "start_ms", 0.5), 1, "start_ms", id="start-fraction"),
    pytest.param(put_field("segments", 1, "start_ms", True), 1, "start_ms", id="start-true"),
    pytest.param(put_field("segments", 1, "end_ms", 0), 1, "end_ms", id="end-equals-start"),
    pytest.param(put_field("segments", 2, "end_ms", 39999), 2, "39999", id="end-before-start"),
    pytest.param(put_field("segments", 1, "valence", 1.5), 1, "valence", id="valence-1.5"),
    pytest.param(put_field("segments", 1, "arousal", -1.01), 1, "arousal", id="arousal--1.01"),
    pytest.param(put_field("segments", 1, "valence", "0.3"), 1, "valence", id="valence-string"),
    pytest.param(put_field("segments", 1, "valence", True), 1, "valence", id="valence-true"),
    pytest.param(put_field("segments", 1, "tags", []), 1, "tags", id="tags-empty"),
    pytest.param(put_field("segments", 1, "tags", [1]), 1, "tags", id="tags-number"),
    pytest.param(put_field("segments", 1, "tags", "calm"), 1, "tags", id="tags-string"),
    pytest.param(put_field("segments", 1, "gems", []), 1, "gems", id="gems-empty"),
    pytest.param(put_field("segments", 1, "gems", ["fear"]), 1, "fear", id="gems-fear"),
    pytest.param(
        put_field("segments", 1, "gems", ["sadness", "sadness"]), 1, "sadness", id="gems-repeated"
    ),
    pytest.param(replace_line("segments", 2, ["a2", "track_a"]), 2, None, id="line-is-list"),
    # 표에 없는 경우. 범위의 다른 어긋남과, 라벨을 이미 담은 구간(a2)의 라벨을 바꾼 것.
    pytest.param(
        put_field("segments", 1, "start_ms", 2147483648), 1, "start_ms", id="start-2147483648"
    ),
    pytest.param(drop_field("segments", 1, "start_ms"), 1, "start_ms", id="start-missing"),
    pytest.param(drop_field("segments", 1, "end_ms"), 1, "end_ms", id="end-missing"),
    pytest.param(put_field("segments", 1, "end_ms", "40000"), 1, "end_ms", id="end-string"),
    pytest.param(put_field("segments", 1, "end_ms", True), 1, "end_ms", id="end-true"),
    pytest.param(put_field("segments", 1, "end_ms", -1), 1, "end_ms", id="end--1"),
    pytest.param(put_field("segments", 1, "start_ms", 50000), 1, "50000", id="start-after-end"),
    pytest.param(put_field("segments", 3, "track_id", 7), 3, "track_id", id="track-id-number"),
    pytest.param(
        put_field("segments", 2, "gems", ["Peacefulness"]), 2, "Peacefulness", id="gems-case"
    ),
    pytest.param(put_field("segments", 2, "arousal", 1.0001), 2, "arousal", id="arousal-above-1"),
]


@pytest.mark.parametrize(("mutation", "line_no", "in_reason"), SEGMENT_LINE_ERROR_CASES)
def test_segment_line_case_is_one_error_on_that_line(
    mutation: Mutation, line_no: int, in_reason: str | None
) -> None:
    """TC-5.3.8: 그 줄의 오류 하나. 다른 줄, 다른 파일(벡터 파일 포함)을 가리키는 오류는 없다.

    track_id가 빠지거나 없는 곡을 가리킨 구간(b1)의 벡터를 "없는 구간을 가리킨다"고 하지 않는다.
    """
    error = assert_single_error(validate_draft(changed(mutation)), SEGMENTS, line_no)

    if in_reason is not None:
        assert in_reason in error.reason, error.reason


def test_end_beyond_the_track_length_is_one_error_naming_both_values() -> None:
    """TC-5.3.8: 2번째 줄의 end_ms를 180001로 바꾸면 2번째 줄의 오류 하나이고, reason에 180001과
    곡의 길이 180000이 있다."""
    error = assert_single_error(
        validate_draft(changed(put_field("segments", 2, "end_ms", 180001))), SEGMENTS, 2
    )

    assert "180001" in error.reason
    assert "180000" in error.reason


def test_end_beyond_the_largest_value_is_an_error_on_that_line() -> None:
    """TC-5.3.8: 1번째 줄의 end_ms를 2147483648로 바꾸면 1번째 줄의 오류가 하나 이상 있다. 다른 줄과
    다른 파일의 오류는 없다."""
    result = validate_draft(changed(put_field("segments", 1, "end_ms", 2147483648)))

    assert result.errors, "오류가 하나도 없다"
    assert set(error_keys(result)) == {(SEGMENTS, 1)}, result.errors
    assert result.tracks is None


def test_end_beyond_the_largest_value_is_an_error_even_when_the_track_length_is_unknown() -> None:
    """end_ms가 MAX_MS를 넘는지는 곡의 길이와 상관없이 검사한다. 곡의 duration_ms를 읽을 수 없어
    길이를 견주지 않을 때에도 그 구간의 줄에 오류 하나가 나온다."""
    draft = changed(
        put_field("tracks", 1, "duration_ms", "180000"),
        put_field("segments", 1, "end_ms", 2147483648),
    )

    result = validate_draft(draft)

    assert sorted(error_keys(result)) == [(SEGMENTS, 1), (TRACKS, 1)], result.errors
    assert result.tracks is None


def test_end_equal_to_the_track_length_passes() -> None:
    """TC-5.3.8: 2번째 줄의 end_ms를 곡의 길이와 같은 180000으로 바꾸면 통과한다."""
    tracks = assert_passes(validate_draft(changed(put_field("segments", 2, "end_ms", 180000))))

    assert segment_of(tracks, "a2").end_ms == 180000


def test_end_beyond_the_length_of_another_track_is_judged_by_its_own_track() -> None:
    """end_ms는 그 구간이 가리키는 곡의 길이와 견준다. b1을 track_c(60000)로 옮기면 70000이
    넘는다."""
    error = assert_single_error(
        validate_draft(changed(put_field("segments", 3, "track_id", "track_c"))), SEGMENTS, 3
    )

    assert "70000" in error.reason
    assert "60000" in error.reason


def test_segment_id_of_200_bytes_passes() -> None:
    """TC-5.3.8: 1번째 줄의 id를 영문자 200자로 바꾸고 벡터 파일의 a1도 같은 ID로 바꾸면
    통과한다."""
    draft = changed(put_field("segments", 1, "id", LATIN_200), set_row_id("a1", LATIN_200))

    tracks = assert_passes(validate_draft(draft))

    assert segment_ids(tracks) == [[LATIN_200, "a2"], ["b1"], []]


@pytest.mark.parametrize(
    ("start_ms", "end_ms", "line_no", "segment_id"),
    [
        pytest.param(0, 95000, 2, "a2", id="overlapping-a1"),
        pytest.param(0, 1, 1, "a1", id="one-millisecond"),
        pytest.param(0, 180000, 1, "a1", id="whole-track"),
    ],
)
def test_overlaps_and_segment_lengths_are_not_rules(
    start_ms: int, end_ms: int, line_no: int, segment_id: str
) -> None:
    """TC-5.3.8: 구간끼리의 겹침은 규칙이 아니고, 구간의 길이에는 하한도 상한도 없다(ADR-061)."""
    draft = changed(
        put_field("segments", line_no, "start_ms", start_ms),
        put_field("segments", line_no, "end_ms", end_ms),
    )

    tracks = assert_passes(validate_draft(draft))

    segment = segment_of(tracks, segment_id)
    assert (segment.start_ms, segment.end_ms) == (start_ms, end_ms)


def test_order_of_the_lines_is_not_a_rule_and_segments_keep_it() -> None:
    """TC-5.3.8: 세 줄의 순서를 b1, a2, a1로 바꿔도 통과한다. 곡마다 구간은 그 곡을 가리키는 줄의
    순서다."""
    draft = normal_music_bundle()
    draft.segments[:] = [draft.segments[2], draft.segments[1], draft.segments[0]]

    tracks = assert_passes(validate_draft(draft))

    assert segment_ids(tracks) == [["a2", "a1"], ["b1"], []]
    expected = {
        segment.external_id: segment for track in normal_tracks() for segment in track.segments
    }
    for track in tracks:
        for segment in track.segments:
            assert segment == expected[segment.external_id]


def test_segments_of_one_track_on_lines_apart_keep_the_line_order() -> None:
    """한 곡의 구간이 다른 곡의 구간 사이에 흩어져 있어도 곡마다 줄의 순서로 모인다."""
    draft = normal_music_bundle()
    draft.segments[:] = [draft.segments[0], draft.segments[2], draft.segments[1]]

    tracks = assert_passes(validate_draft(draft))

    assert segment_ids(tracks) == [["a1", "a2"], ["b1"], []]


def test_labels_written_as_null_are_the_same_as_not_written() -> None:
    """TC-5.3.8: 평가 라벨 네 필드를 모두 null로 적어도 통과하고, 적지 않은 것과 결과가
    같다(ADR-041)."""
    nulls = combine(
        *(
            put_field("segments", line_no, label, None)
            for line_no in (1, 3)
            for label in ("valence", "arousal", "tags", "gems")
        )
    )

    result = validate_draft(changed(nulls))

    assert assert_passes(result) == normal_tracks()
    assert result.ignored_fields == ()


@pytest.mark.parametrize(
    ("label", "value"),
    [
        pytest.param("valence", -1, id="valence--1"),
        pytest.param("valence", 1, id="valence-1"),
        pytest.param("valence", 0, id="valence-0"),
        pytest.param("arousal", -1, id="arousal--1"),
        pytest.param("arousal", 1, id="arousal-1"),
    ],
)
def test_valence_and_arousal_accept_the_closed_interval(label: str, value: int) -> None:
    """TC-5.3.8: valence를 -1, 1, 0으로, arousal을 -1, 1로 적으면 각각 통과하고 그 값이 담긴다."""
    tracks = assert_passes(validate_draft(changed(put_field("segments", 1, label, value))))

    segment = segment_of(tracks, "a1")
    assert getattr(segment, label) == float(value)
    other = "arousal" if label == "valence" else "valence"
    assert getattr(segment, other) is None


def test_tags_alone_are_accepted() -> None:
    """TC-5.3.8: tags만 ["calm"]으로 적고 나머지 라벨은 적지 않으면 통과한다. 넷 가운데 일부만
    있어도 된다."""
    tracks = assert_passes(validate_draft(changed(put_field("segments", 1, "tags", ["calm"]))))

    assert labels_of(segment_of(tracks, "a1")) == (None, None, ("calm",), None)


def test_gems_from_the_nine_dimensions_are_accepted() -> None:
    gems = list(GEMS_DIMENSIONS)

    tracks = assert_passes(validate_draft(changed(put_field("segments", 3, "gems", gems))))

    assert segment_of(tracks, "b1").gems == tuple(gems)


def test_errors_on_several_segment_lines_are_all_returned() -> None:
    """한 줄의 오류에서 멈추지 않는다. 세 줄에 하나씩 넣은 오류가 모두 나온다."""
    draft = changed(
        put_field("segments", 1, "start_ms", -1),
        put_field("segments", 2, "gems", ["fear"]),
        put_field("segments", 3, "track_id", "ghost_track"),
    )

    result = validate_draft(draft)

    assert Counter(error_keys(result)) == Counter([(SEGMENTS, 1), (SEGMENTS, 2), (SEGMENTS, 3)])
    assert result.tracks is None


def test_segments_file_named_in_the_manifest_is_read() -> None:
    """구간 파일은 manifest.json의 files.segments에 적힌 이름이다. 오류도 그 이름으로 올린다."""
    draft = changed(put("files.segments", "parts.jsonl"), put_field("segments", 2, "valence", 1.5))
    assert draft.segments_file == "parts.jsonl"

    assert_single_error(validate_draft(draft), "parts.jsonl", 2)


# --- TC-5.3.9 벡터 파일의 경우 -----------------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 구간의 ID). 표의 "오류" 행을 모두 옮겼다. 한 칸에 /로 나뉜
# 경우는 각각 한 케이스다. "표에 없는 경우"라고 적은 것은 틀린 구현을 걸러 내려고 더한 케이스다.
VECTOR_FILE_CASES = [
    pytest.param(edit_vector("a2", lambda values: values[:511]), "a2", id="511-values"),
    pytest.param(edit_vector("a2", lambda values: [*values, 0.0]), "a2", id="513-values"),
    pytest.param(edit_vector("a2", value_at(7, math.nan)), "a2", id="nan"),
    pytest.param(edit_vector("a2", value_at(7, math.inf)), "a2", id="positive-infinity"),
    pytest.param(edit_vector("a2", value_at(7, -math.inf)), "a2", id="negative-infinity"),
    pytest.param(edit_vector("a2", lambda values: [0.0] * len(values)), "a2", id="all-zero"),
    pytest.param(remove_row("a2"), "a2", id="row-missing"),
    pytest.param(add_row("ghost", unit_vector(512, seed=99)), "ghost", id="ghost-row"),
    pytest.param(repeat_row("a2"), "a2", id="row-twice"),
    # 표에 없는 경우.
    pytest.param(edit_vector("a2", value_at(7, True)), "a2", id="true-among-values"),
    pytest.param(edit_vector("a2", value_at(7, "0.1")), "a2", id="string-among-values"),
    pytest.param(null_vector("a2"), "a2", id="null-row"),
    pytest.param(
        edit_vector("a2", lambda values: [math.nan, math.inf, *values[2:-1], math.nan]),
        "a2",
        id="several-nans-in-one-vector",
    ),
]


@pytest.mark.parametrize(("mutation", "segment_id"), VECTOR_FILE_CASES)
def test_vector_file_case_is_one_error_naming_the_segment(
    mutation: Mutation, segment_id: str
) -> None:
    """TC-5.3.9: 벡터 파일의 오류 하나이고(line_no 없음) reason에 그 구간의 ID가 있다. 정규화한 수에
    세지 않는다."""
    result = validate_draft(changed(mutation))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert segment_id in error.reason, error.reason
    assert result.normalized_embeddings == ()


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(value_at(7, math.nan), id="nan"),
        pytest.param(value_at(7, math.inf), id="positive-infinity"),
        pytest.param(value_at(7, -math.inf), id="negative-infinity"),
        pytest.param(lambda values: [0.0] * len(values), id="all-zero"),
    ],
)
def test_broken_vector_is_not_counted_as_normalized(broken: VectorEdit) -> None:
    """TC-5.3.9: NaN, 무한대, 길이 0인 벡터는 오류이고 정규화한 수에 세지 않는다.

    같은 파일에 길이가 2인 벡터를 하나 두어, 오류가 있어도 정규화한 수는 센다는 것과 그 수가 1이라는
    것을 함께 본다. 오류가 있으면 아무것도 세지 않는 구현도 "세지 않는다"를 지키는 것처럼 보이기
    때문이다.
    """
    result = validate_draft(changed(edit_vector("a1", scaled(2.0)), edit_vector("a2", broken)))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "a2" in error.reason
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=MUQ_VECTORS, count=1),)


def float64_unit_vector(dim: int, seed: int) -> list[float]:
    """길이가 1인 벡터를 64비트 실수로 다시 나눈 것. 32비트 실수로는 나타낼 수 없는 값이 섞인다."""
    values = [value * (1 + seed * 1e-9) + 1e-12 for value in unit_vector(dim, seed=seed)]
    norm = math.sqrt(math.fsum(value * value for value in values))
    return [value / norm for value in values]


def test_vector_values_in_64_bit_pass_as_they_are() -> None:
    """TC-5.3.9: 벡터의 값을 64비트 실수로 담아도 통과하고, 32비트로 반올림하지 않고 받은 값 그대로
    담긴다."""
    draft = normal_music_bundle()
    draft.vectors[MUQ_VECTORS] = [
        (segment_id, float64_unit_vector(512, seed=n))
        for n, (segment_id, _) in enumerate(draft.vectors[MUQ_VECTORS])
    ]
    received = dict(draft.vectors[MUQ_VECTORS])
    # 전제: 32비트 실수로는 나타낼 수 없는 값이다.
    assert any(value != array("f", [value])[0] for value in received["a1"])

    result = validate_draft(draft)

    tracks = assert_passes(result)
    assert result.normalized_embeddings == ()
    for name, values in received.items():
        assert list(segment_of(tracks, name).embeddings["muq-mulan"]) == values


def test_vector_values_in_a_64_bit_parquet_pass_through_the_adapter() -> None:
    """TC-5.3.9: 64비트 실수로 쓴 실제 Parquet를 어댑터로 읽어 검증해도 통과하고 값이 그대로다."""
    draft = normal_music_bundle()
    draft.vectors[MUQ_VECTORS] = [
        (segment_id, float64_unit_vector(512, seed=n))
        for n, (segment_id, _) in enumerate(draft.vectors[MUQ_VECTORS])
    ]
    bundle = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES).read(
        music_to_zip_bytes(draft, float_type="float64")
    )
    assert bundle.errors == []

    tracks = assert_passes(validate(bundle))

    for segment_id, values in draft.vectors[MUQ_VECTORS]:
        assert list(segment_of(tracks, segment_id).embeddings["muq-mulan"]) == values


def test_second_model_file_is_checked_too() -> None:
    """TC-5.3.9의 마지막 행: 모델 두 개를 담은 묶음에서 둘째 모델의 파일에만 b1의 행이 없으면, 둘째
    모델의 파일을 가리키는 오류 하나다. 첫 모델의 파일만 검사하면 실패한다."""
    draft = changed_two_models(remove_row("b1", file=RANDOM_VECTORS))

    error = assert_single_error(validate_draft(draft), RANDOM_VECTORS, None)
    assert "b1" in error.reason


@pytest.mark.parametrize("row_id", [pytest.param(7, id="number"), pytest.param(None, id="null")])
def test_row_id_that_is_not_a_string_is_one_error(row_id: Any) -> None:
    """행의 id가 문자열이 아니면 그 파일의 오류 하나다. 그 행이 어느 구간의 것인지 알 수 없으므로
    "구간 a2에 벡터가 없다"는 오류를 따라 내지 않는다."""
    error = assert_single_error(
        validate_draft(changed(set_row_id("a2", row_id))), MUQ_VECTORS, None
    )

    assert "id" in error.reason


# --- TC-5.3.10 오류를 모두 모은다 --------------------------------------------------------


def test_five_changes_are_reported_in_every_place() -> None:
    """TC-5.3.10의 앞의 경우: 다섯 곳을 한꺼번에 바꾸면 tracks.jsonl의 1번째와 2번째 줄,
    segments.jsonl의 2번째와 3번째 줄, 벡터 파일을 가리키는 오류가 있다.

    곳마다 정확히 하나이며 다른 오류는 없다. 1번째 곡의 ID가 형식에 맞지 않아도 a1, a2가 "없는 곡을
    가리킨다"는 오류는 따라 나오지 않고, license가 빈 2번째 곡의 길이로 b1의 end_ms를 견준다.
    """
    result = validate_draft(
        changed(
            put_field("tracks", 1, "id", "Track A"),
            put_field("tracks", 2, "license", ""),
            put_field("segments", 2, "valence", 1.5),
            put_field("segments", 3, "end_ms", 240001),
            edit_vector("a1", value_at(0, math.nan)),
        )
    )

    assert Counter(error_keys(result)) == Counter(
        [(TRACKS, 1), (TRACKS, 2), (SEGMENTS, 2), (SEGMENTS, 3), (MUQ_VECTORS, None)]
    ), result.errors
    assert "Track A" in errors_on(result, TRACKS, 1)[0].reason
    assert "license" in errors_on(result, TRACKS, 2)[0].reason
    assert "valence" in errors_on(result, SEGMENTS, 2)[0].reason
    assert "240001" in errors_on(result, SEGMENTS, 3)[0].reason
    assert "a1" in errors_on(result, MUQ_VECTORS, None)[0].reason
    assert result.tracks is None


def bundle_with_tracks(count: int) -> MusicBundleDraft:
    """곡이 count개이고 곡마다 구간 하나와 muq-mulan 벡터 하나가 있는 정상 묶음.

    곡의 ID는 t1부터, 구간의 ID는 s1부터이며 n번째 곡이 n번째 줄이다.
    """
    draft = normal_music_bundle()
    draft.tracks[:] = [
        {
            "id": f"t{n}",
            "title": f"Song {n}",
            "artist": "Example Artist",
            "duration_ms": 60000,
            "audio_file": f"t{n}.mp3",
            "license": "CC0-1.0",
            "attribution": f"Song {n} by Example Artist",
        }
        for n in range(1, count + 1)
    ]
    draft.segments[:] = [
        {"id": f"s{n}", "track_id": f"t{n}", "start_ms": 0, "end_ms": 30000}
        for n in range(1, count + 1)
    ]
    draft.vectors = {
        MUQ_VECTORS: [(f"s{n}", unit_vector(512, seed=n)) for n in range(1, count + 1)]
    }
    return draft


def test_three_hundred_errors_are_all_returned() -> None:
    """TC-5.3.10의 뒤의 경우: 곡이 300개인 묶음의 모든 줄에서 artist를 빼면 오류가 정확히 300개이고,
    줄마다 하나다. 첫 오류에서 멈추거나 오류의 수를 자르면 실패한다."""
    draft = bundle_with_tracks(300)
    # 전제: 빼기 전에는 통과하는 묶음이다.
    assert len(assert_passes(validate_draft(draft))) == 300
    for line in draft.tracks:
        del line["artist"]

    result = validate_draft(draft)

    assert len(result.errors) == 300
    assert sorted(error_keys(result), key=lambda key: key[1] or 0) == [
        (TRACKS, n) for n in range(1, 301)
    ]
    assert all("artist" in error.reason for error in result.errors)
    assert result.tracks is None


# --- TC-5.3.11 규격에 없는 필드 ----------------------------------------------------------

# 규격에 없는 필드에 넣는 값. 결과의 곡과 구간 어디에도 나오면 안 된다.
IGNORED_MARK = "IGNORED-VALUE"
IGNORED_NUMBER = 987654321


def bundle_with_unknown_fields() -> MusicBundleDraft:
    """TC-5.3.11의 묶음. 규격에 없는 필드 다섯 가지를 여러 파일, 여러 줄에 더했다."""
    return changed(
        put("note", f"{IGNORED_MARK}-note"),
        put("embedding_models.0.revision", f"{IGNORED_MARK}-revision"),
        put_field("tracks", 1, "album", f"{IGNORED_MARK}-album-1"),
        put_field("tracks", 3, "album", f"{IGNORED_MARK}-album-3"),
        put_field("tracks", 2, "licence", f"{IGNORED_MARK}-licence"),
        put_field("segments", 1, "snippet_count", IGNORED_NUMBER),
        put_field("segments", 3, "snippet_count", IGNORED_NUMBER),
    )


def test_unknown_fields_are_ignored_once_per_file_and_field() -> None:
    """TC-5.3.11: 오류가 없고, 무시한 필드는 정확히 다섯 개이며 겹치는 항목이 없다.

    같은 필드가 여러 줄에 있어도 한 번만 담고, 이름을 잘못 적은 필드(licence)도 무시한 필드다.
    결과의 곡과 구간에는 이 필드들의 값이 어디에도 없으며, 받은 필드는 그대로 담긴다.
    """
    result = validate_draft(bundle_with_unknown_fields())

    tracks = assert_passes(result)
    assert len(result.ignored_fields) == 5, result.ignored_fields
    assert set(result.ignored_fields) == {
        IgnoredField(file=MANIFEST, field="note"),
        IgnoredField(file=MANIFEST, field="embedding_models.revision"),
        IgnoredField(file=TRACKS, field="album"),
        IgnoredField(file=TRACKS, field="licence"),
        IgnoredField(file=SEGMENTS, field="snippet_count"),
    }
    found = list(leaves(tracks))
    assert not [leaf for leaf in found if isinstance(leaf, str) and IGNORED_MARK in leaf]
    assert {"note", "revision", "album", "licence", "snippet_count"}.isdisjoint(
        leaf for leaf in found if isinstance(leaf, str)
    )
    assert IGNORED_NUMBER not in [leaf for leaf in found if isinstance(leaf, int)]
    assert tracks == normal_tracks()


def test_unknown_fields_are_collected_even_when_there_are_errors() -> None:
    """무시한 필드는 오류가 아니다. 다른 오류가 있어도 모으며, 오류로 올리지 않는다."""
    draft = bundle_with_unknown_fields()
    put_field("segments", 2, "valence", 1.5)(draft)

    result = validate_draft(draft)

    assert error_keys(result) == [(SEGMENTS, 2)], result.errors
    assert len(result.ignored_fields) == 5


def test_book_field_in_the_manifest_is_one_ignored_field() -> None:
    """TC-5.3.5의 마지막 행: 책 묶음의 필드인 book을 더하면 통과하고, 무시한 필드에 book이 있다.

    book은 통째로 무시하므로 그 안의 필드를 따로 담지 않는다.
    """
    draft = changed(put("book", {"id": "sample-novel", "title": "견본 소설", "chapters": []}))

    result = validate_draft(draft)

    assert assert_passes(result) == normal_tracks()
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="book"),)


def test_unknown_field_of_files_is_ignored_with_its_path() -> None:
    """manifest.json의 files 안의 규격에 없는 필드도 무시한 필드다. 이름은 files.로 시작한다.

    files.embeddings의 키는 모델의 이름이지 필드가 아니므로 견주지 않는다.
    """
    draft = changed(put("files.sentences", "sentences.jsonl"))

    result = validate_draft(draft)

    assert_passes(result)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="files.sentences"),)


def test_fields_of_the_contract_are_not_ignored() -> None:
    """규격에 있는 필드는 무시한 필드가 아니다. 라벨 네 필드를 모두 적은 구간도 그렇다."""
    draft = changed(
        put_field("segments", 1, "valence", 0.1),
        put_field("segments", 1, "arousal", 0.2),
        put_field("segments", 1, "tags", ["warm"]),
        put_field("segments", 1, "gems", ["tenderness"]),
    )

    result = validate_draft(draft)

    assert_passes(result)
    assert result.ignored_fields == ()


# --- TC-5.3.12 정규화의 경계 -------------------------------------------------------------

TEST_MODEL = EmbeddingModelInfo(name="test-model", dim=4)
TEST_MODEL_VECTORS = segment_vector_file_name("test-model")


def bundle_with_vectors(vectors: Sequence[list[float]]) -> MusicBundleDraft:
    """test-model(4차원) 하나로 구간마다 vectors의 벡터를 담은 묶음.

    구간의 ID는 v0, v1, ...이고 모두 track_a의 구간이며, n번째 구간은 n초에서 n+1초까지다.
    """
    draft = normal_music_bundle(models=(("test-model", 4),))
    draft.segments[:] = [
        {"id": f"v{n}", "track_id": "track_a", "start_ms": n * 1000, "end_ms": (n + 1) * 1000}
        for n in range(len(vectors))
    ]
    draft.vectors = {
        TEST_MODEL_VECTORS: [(f"v{n}", list(values)) for n, values in enumerate(vectors)]
    }
    return draft


def validate_with_test_model(draft: MusicBundleDraft) -> MusicValidation:
    return validate(music_to_read_bundle(draft), models=(TEST_MODEL,))


def test_only_vectors_off_by_more_than_the_tolerance_are_normalized() -> None:
    """TC-5.3.12: 길이가 1.0, 1.0009, 0.9991, 1.0011, 0.9989, 2.0인 64비트 벡터 여섯 개.

    오류가 없고, normalized_embeddings는 그 벡터 파일 하나이며 count가 3이다. 앞의 셋은 받은 값과
    똑같고(다시 나누지 않음), 뒤의 셋은 길이가 1과 1e-6 안에서 같고 방향이 받은 벡터와 같다. 경계를
    0.01이나 0.0001로 두거나, 길이가 맞는 벡터까지 다시 나누거나, 수를 세지 않거나, 정규화가 필요한
    벡터를 오류로 거부하면 실패한다.
    """
    lengths = (1.0, 1.0009, 0.9991, 1.0011, 0.9989, 2.0)
    received = [scaled(length)(unit_vector(4, seed=n)) for n, length in enumerate(lengths)]

    result = validate_with_test_model(bundle_with_vectors(received))

    tracks = assert_passes(result)
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=TEST_MODEL_VECTORS, count=3),)
    assert segment_ids(tracks) == [[f"v{n}" for n in range(6)], [], []]
    stored = [list(segment_of(tracks, f"v{n}").embeddings["test-model"]) for n in range(6)]
    for n in range(3):
        assert stored[n] == received[n], f"길이 {lengths[n]}인 벡터를 다시 나눴다"
    for n in range(3, 6):
        assert abs(length_of(stored[n]) - 1.0) <= 1e-6, (lengths[n], length_of(stored[n]))
        assert math.isclose(cosine(stored[n], received[n]), 1.0, abs_tol=1e-12)
        assert stored[n] != received[n]


def test_normalized_vectors_are_counted_per_file() -> None:
    """정규화한 수는 파일별로 센다. test-random 파일의 벡터 둘만 길이가 2이면 그 파일의 항목 하나만
    있고 count가 2다. 정규화한 벡터가 없는 muq-mulan 파일을 count 0으로 담으면 실패한다."""
    draft = changed_two_models(
        edit_vector("a1", scaled(2.0), file=RANDOM_VECTORS),
        edit_vector("b1", scaled(2.0), file=RANDOM_VECTORS),
    )

    result = validate_draft(draft)

    tracks = assert_passes(result)
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=RANDOM_VECTORS, count=2),)
    received = dict(draft.vectors[RANDOM_VECTORS])
    for segment_id in ("a1", "b1"):
        stored = list(segment_of(tracks, segment_id).embeddings["test-random"])
        assert abs(length_of(stored) - 1.0) <= 1e-6
        assert math.isclose(cosine(stored, received[segment_id]), 1.0, abs_tol=1e-12)
    assert list(segment_of(tracks, "a2").embeddings["test-random"]) == received["a2"]


def test_normalization_is_counted_even_when_there_are_errors() -> None:
    """정규화한 수는 오류가 있어도 찾은 만큼 담는다. 오류는 정규화한 벡터와 상관없는 곳 하나다."""
    result = validate_draft(
        changed(edit_vector("b1", scaled(3.0)), put_field("tracks", 2, "artist", ""))
    )

    assert error_keys(result) == [(TRACKS, 2)], result.errors
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=MUQ_VECTORS, count=1),)


# --- 따라 나오는 오류를 만들지 않는다 ---------------------------------------------------

# 곡의 줄을 바꾼 경우. (바꾼 곳, 오류가 나는 tracks.jsonl의 줄). 앞의 다섯은 TC-5.3.6의 표에서
# "segments.jsonl을 가리키는 오류는 세지 않습니다"나 "~는 오류는 나오지 않습니다"라고 적은 행이다.
# 이제는 segments.jsonl과 벡터 파일의 오류가 없다는 것까지 본다(오류 하나). 나머지는 표에 없는
# 경우이며, 구간이 실제로 그 곡을 가리키는 1번째 줄(a1, a2)이나 2번째 줄(b1)을 바꿨다.
TRACK_LINE_WITHOUT_FOLLOWING_ERRORS = [
    pytest.param(put_field("tracks", 1, "id", "Track A"), 1, id="tc-5.3.6-id-out-of-format"),
    pytest.param(put_field("tracks", 3, "id", "track_a"), 3, id="tc-5.3.6-id-repeated"),
    pytest.param(drop_field("tracks", 2, "title"), 2, id="tc-5.3.6-title-missing"),
    pytest.param(put_field("tracks", 2, "title", 7), 2, id="tc-5.3.6-title-number"),
    pytest.param(drop_field("tracks", 2, "duration_ms"), 2, id="tc-5.3.6-duration-missing"),
    pytest.param(drop_field("tracks", 1, "id"), 1, id="id-missing"),
    pytest.param(put_field("tracks", 1, "id", 7), 1, id="id-number"),
    pytest.param(put_field("tracks", 1, "id", "track_a\x00"), 1, id="id-nul"),
    pytest.param(put_field("tracks", 1, "id", "track_A"), 1, id="id-one-letter-off"),
    pytest.param(put_field("tracks", 2, "id", "track_a"), 2, id="id-repeated-leaving-b1-alone"),
    pytest.param(replace_line("tracks", 1, ["track_a"]), 1, id="line-is-list"),
    pytest.param(put_field("tracks", 1, "duration_ms", 0), 1, id="duration-0"),
    pytest.param(put_field("tracks", 1, "duration_ms", -1), 1, id="duration--1"),
    pytest.param(put_field("tracks", 1, "duration_ms", "180000"), 1, id="duration-string"),
    pytest.param(put_field("tracks", 1, "duration_ms", True), 1, id="duration-true"),
    pytest.param(put_field("tracks", 1, "duration_ms", 1.5), 1, id="duration-fraction"),
    pytest.param(put_field("tracks", 1, "duration_ms", None), 1, id="duration-null"),
]


@pytest.mark.parametrize(("mutation", "line_no"), TRACK_LINE_WITHOUT_FOLLOWING_ERRORS)
def test_track_line_error_adds_no_segment_or_vector_error(mutation: Mutation, line_no: int) -> None:
    """곡의 줄에 오류가 있어도 그 곡의 구간에 따라 나오는 오류를 만들지 않는다.

    - id를 읽을 수 있으면(형식이 틀리거나 앞 줄과 겹쳐도) 그 곡의 구간을 "없는 곡을 가리킨다"고
      하지 않는다. id를 읽을 수 없거나 형식이 틀리거나 겹친 곡이 있으면 곡 ID의 집합을 다 알 수
      없으므로, 어느 구간도 "없는 곡을 가리킨다"고 하지 않는다.
    - duration_ms를 읽을 수 없으면(없음, 타입이나 범위가 틀림) 그 곡의 구간에 "곡의 길이를 넘는다"는
      오류를 내지 않는다.
    """
    assert_single_error(validate_draft(changed(mutation)), TRACKS, line_no)


def test_segment_beyond_a_valid_track_length_is_reported() -> None:
    """읽을 수 있는 곡의 길이는 견준다. b1(end_ms 70000)의 곡의 길이를 30000으로 바꾸면 구간의 오류
    하나이고 reason에 70000과 30000이 있다."""
    error = assert_single_error(
        validate_draft(changed(put_field("tracks", 2, "duration_ms", 30000))), SEGMENTS, 3
    )

    assert "70000" in error.reason
    assert "30000" in error.reason


def test_track_length_is_compared_even_when_the_track_line_has_other_errors() -> None:
    """곡의 줄에 다른 오류가 있어도 duration_ms를 읽을 수 있으면 그 곡의 구간과 견준다."""
    draft = changed(
        put_field("tracks", 2, "license", ""), put_field("tracks", 2, "duration_ms", 30000)
    )

    result = validate_draft(draft)

    assert Counter(error_keys(result)) == Counter([(TRACKS, 2), (SEGMENTS, 3)]), result.errors


def test_track_set_is_compared_when_every_track_id_is_known() -> None:
    """곡 ID의 집합을 다 알면, 곡의 줄에 다른 오류가 있어도 없는 곡을 가리키는 구간을 찾는다."""
    draft = changed(
        put_field("tracks", 2, "artist", ""), put_field("segments", 1, "track_id", "ghost_track")
    )

    result = validate_draft(draft)

    assert Counter(error_keys(result)) == Counter([(TRACKS, 2), (SEGMENTS, 1)]), result.errors
    assert "ghost_track" in errors_on(result, SEGMENTS, 1)[0].reason


@pytest.mark.parametrize(
    ("mutation", "line_no"),
    [
        pytest.param(put_field("segments", 2, "start_ms", -1), 2, id="start--1"),
        pytest.param(put_field("segments", 2, "end_ms", 39999), 2, id="end-before-start"),
        pytest.param(put_field("segments", 2, "end_ms", 180001), 2, id="end-beyond-track"),
        pytest.param(put_field("segments", 2, "track_id", "ghost_track"), 2, id="track-id-ghost"),
        pytest.param(drop_field("segments", 2, "track_id"), 2, id="track-id-missing"),
        pytest.param(put_field("segments", 2, "gems", ["fear"]), 2, id="gems-fear"),
        pytest.param(put_field("segments", 2, "id", "x" * 201), 2, id="id-too-long-vector-row-a2"),
    ],
)
def test_segment_line_with_a_readable_id_keeps_its_vector(mutation: Mutation, line_no: int) -> None:
    """구간의 줄에 다른 오류가 있어도 id를 읽을 수 있으면, 그 구간의 벡터를 "없는 구간을 가리킨다"고
    하지 않는다. 오류는 그 줄의 것 하나다.

    마지막 경우는 id가 너무 길어 그 줄의 오류이고, 벡터 파일은 그 구간을 옛 ID(a2)로 가리킨다. 그
    구간을 다른 ID로 가리켰을 수 있으므로 a2의 행을 "없는 구간을 가리킨다"고 하지 않는다.
    """
    assert_single_error(validate_draft(changed(mutation)), SEGMENTS, line_no)


def test_vectors_of_a_segment_with_other_errors_are_still_checked() -> None:
    """id를 읽을 수 있는 구간이면 다른 오류가 있어도 그 구간의 벡터가 있는지와 값을 검사한다.
    "벡터가 없다"는 오류는 벡터가 정말 없을 때에만 낸다."""
    result = validate_draft(
        changed(
            put_field("segments", 2, "valence", 1.5),
            remove_row("a2"),
            put_field("segments", 3, "start_ms", -1),
            edit_vector("b1", value_at(0, math.nan)),
        )
    )

    assert Counter(error_keys(result)) == Counter(
        [(SEGMENTS, 2), (SEGMENTS, 3), (MUQ_VECTORS, None), (MUQ_VECTORS, None)]
    ), result.errors
    vector_reasons = [error.reason for error in result.errors if error.file == MUQ_VECTORS]
    assert any("a2" in reason for reason in vector_reasons), vector_reasons
    assert any("b1" in reason for reason in vector_reasons), vector_reasons


def test_repeated_segment_id_still_checks_that_other_segments_have_vectors() -> None:
    result = validate_draft(changed(put_field("segments", 2, "id", "a1"), remove_row("b1")))

    assert Counter(error_keys(result)) == Counter([(SEGMENTS, 2), (MUQ_VECTORS, None)])
    [vector_error] = errors_on(result, MUQ_VECTORS, None)
    assert "b1" in vector_error.reason


def changed_from(draft: MusicBundleDraft, *mutations: Mutation) -> MusicBundleDraft:
    """draft의 복사본에 mutations를 적용한다."""
    copied = copy.deepcopy(draft)
    for mutate in mutations:
        mutate(copied)
    return copied


B1_VECTOR_MISSING = (MUQ_VECTORS, None)

# 구간의 ID를 다 알 수 없는 경우. (읽은 묶음을 만드는 함수, 기대하는 오류의 (file, line_no)).
# 어느 경우든 벡터 파일에 없는 구간(ghost)의 행을 더하고 b1의 행을 뺀다. ghost의 행은 오류가
# 아니다. b1의 줄을 읽었으면 b1의 벡터가 없다는 오류 하나가 나온다(B1_VECTOR_MISSING).
UNKNOWN_SEGMENT_ID_CASES = [
    pytest.param(
        lambda draft: music_to_read_bundle(changed_from(draft, drop_field("segments", 2, "id"))),
        [(SEGMENTS, 2), B1_VECTOR_MISSING],
        id="id-missing",
    ),
    pytest.param(
        lambda draft: music_to_read_bundle(changed_from(draft, put_field("segments", 2, "id", 7))),
        [(SEGMENTS, 2), B1_VECTOR_MISSING],
        id="id-number",
    ),
    pytest.param(
        lambda draft: music_to_read_bundle(
            changed_from(draft, put_field("segments", 2, "id", "a2\x00"))
        ),
        [(SEGMENTS, 2), B1_VECTOR_MISSING],
        id="id-nul",
    ),
    pytest.param(
        lambda draft: music_to_read_bundle(
            changed_from(draft, put_field("segments", 2, "id", "a2\ud800"))
        ),
        [(SEGMENTS, 2), B1_VECTOR_MISSING],
        id="id-surrogate",
    ),
    pytest.param(
        lambda draft: music_to_read_bundle(
            changed_from(draft, replace_line("segments", 2, ["a2"]))
        ),
        [(SEGMENTS, 2), B1_VECTOR_MISSING],
        id="line-is-list",
    ),
    pytest.param(
        lambda draft: without_lines(music_to_read_bundle(draft), SEGMENTS, 2),
        [B1_VECTOR_MISSING],
        id="line-unread-by-adapter",
    ),
    pytest.param(
        lambda draft: without_file(music_to_read_bundle(draft), SEGMENTS),
        [],
        id="file-unread-by-adapter",
    ),
    pytest.param(
        lambda draft: music_to_read_bundle(changed_from(draft, put("files.segments", 7))),
        [(MANIFEST, None)],
        id="file-name-unknown",
    ),
]


@pytest.mark.parametrize(("make_bundle", "expected"), UNKNOWN_SEGMENT_ID_CASES)
def test_unknown_segment_ids_skip_only_the_check_for_rows_of_missing_segments(
    make_bundle: Callable[[MusicBundleDraft], ReadBundle], expected: list[tuple[str, int | None]]
) -> None:
    """구간의 ID를 다 알 수 없으면 "없는 구간을 가리킨다"를 견주지 않는다. 하지만 ID를 읽은 구간에
    벡터가 없다는 것은 다른 줄의 ID와 관계없이 판정할 수 있으므로 낸다. 책 묶음의 장면과 같은
    규칙이다.

    id를 읽을 수 없거나 저장할 수 없는 줄, 어댑터가 읽지 못한 줄, 읽지 못한 구간 파일, 어느 파일인지
    알 수 없는 구간 파일이 여기에 해당한다.
    """
    draft = changed(add_row("ghost", unit_vector(512, seed=99)), remove_row("b1"))

    result = validate(make_bundle(draft))

    assert error_keys(result) == expected, result.errors
    assert result.tracks is None
    vector_reasons = [error.reason for error in result.errors if error.file == MUQ_VECTORS]
    assert all("b1" in reason and "ghost" not in reason for reason in vector_reasons), (
        vector_reasons
    )


def test_vector_values_are_checked_even_when_segment_ids_are_unknown() -> None:
    """견주지 않는 것은 구간의 참조뿐이다. 벡터의 값은 구간 파일을 읽지 못해도 검사한다."""
    draft = changed(edit_vector("b1", value_at(0, math.nan)))

    result = validate(without_file(music_to_read_bundle(draft), SEGMENTS))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "b1" in error.reason


def test_tracks_file_the_adapter_could_not_read_skips_track_references_and_lengths() -> None:
    """어댑터가 읽지 못한 tracks.jsonl이면 구간의 track_id가 묶음에 있는 곡인지와 곡의 길이를
    넘는지를 견주지 않는다. 어댑터가 이미 그 파일의 오류를 올렸다."""
    draft = changed(
        put_field("segments", 3, "track_id", "ghost_track"),
        put_field("segments", 2, "end_ms", 200000),
    )

    result = validate(without_file(music_to_read_bundle(draft), TRACKS))

    assert result.errors == ()
    assert result.tracks is None


@pytest.mark.parametrize(
    ("mutation", "line_no"),
    [
        pytest.param(put_field("segments", 1, "valence", 1.5), 1, id="label"),
        pytest.param(put_field("segments", 1, "start_ms", 50000), 1, id="start-after-end"),
        pytest.param(put_field("segments", 3, "id", "a1"), 3, id="id-repeated"),
    ],
)
def test_segments_are_checked_on_their_own_when_the_tracks_file_is_unread(
    mutation: Mutation, line_no: int
) -> None:
    """곡 파일을 읽지 못해도 곡 파일과 상관없는 구간의 규칙(라벨, start_ms < end_ms, ID의 중복)은
    검사한다. 그 오류는 곡 파일 때문에 따라 나오는 오류가 아니다."""
    result = validate(without_file(music_to_read_bundle(changed(mutation)), TRACKS))

    assert_single_error(result, SEGMENTS, line_no)


def test_track_line_the_adapter_could_not_read_skips_only_the_track_references() -> None:
    """곡 파일의 줄 하나를 읽지 못하면 곡 ID의 집합을 다 알 수 없으므로 "없는 곡을 가리킨다"를
    견주지 않는다. 읽은 곡의 길이는 그대로 견준다."""
    draft = changed(
        put_field("segments", 3, "track_id", "ghost_track"),
        put_field("segments", 1, "end_ms", 190000),
    )

    result = validate(without_lines(music_to_read_bundle(draft), TRACKS, 2))

    error = assert_single_error(result, SEGMENTS, 1)
    assert "190000" in error.reason


def test_bundle_without_tracks_adds_no_error_for_its_segments() -> None:
    """곡이 하나도 없는 묶음은 tracks.jsonl의 오류 하나다. 구간마다 "없는 곡을 가리킨다"는 오류를
    따라 내지 않는다."""
    draft = changed(set_lines("tracks", []))

    assert_single_error(validate_draft(draft), TRACKS, None)


def test_segments_file_missing_without_a_read_error_is_reported() -> None:
    """어댑터가 오류 없이 구간 파일을 빠뜨리면(약속을 어긴 묶음) 그 파일의 오류를 낸다."""
    bundle = without_file(music_to_read_bundle(normal_music_bundle()), SEGMENTS, reported=False)

    assert_single_error(validate(bundle), SEGMENTS, None)


def test_segment_lines_the_adapter_could_not_read_leave_no_tracks() -> None:
    """어댑터가 읽지 못한 구간의 줄이 있으면 곡의 구간이 빠지므로 곡을 돌려주지 않는다. 결과의
    errors는 이 로직이 찾은 오류뿐이다."""
    bundle = without_lines(music_to_read_bundle(changed(remove_row("b1"))), SEGMENTS, 3)

    result = validate(bundle)

    assert result.errors == ()
    assert result.tracks is None


def test_vector_file_the_adapter_could_not_read_adds_no_error() -> None:
    """어댑터가 읽지 못한 벡터 파일은 검사하지 않는다. 어댑터가 이미 그 파일의 오류를 올렸다."""
    result = validate(without_vector_file(music_to_read_bundle(normal_music_bundle()), MUQ_VECTORS))

    assert result.errors == ()
    assert result.tracks is None


def test_vector_file_missing_without_a_read_error_is_reported() -> None:
    """어댑터가 약속과 달리 오류 없이 벡터 파일을 빠뜨리면 그 파일의 오류 하나를 낸다. 벡터가 없는
    구간을 담은 곡을 오류 없이 돌려주지 않기 위해서다."""
    bundle = without_vector_file(
        music_to_read_bundle(normal_music_bundle()), MUQ_VECTORS, reported=False
    )

    assert_single_error(validate(bundle), MUQ_VECTORS, None)


@pytest.mark.parametrize(
    "model_change",
    [
        pytest.param(put("embedding_models.0.dim", 256), id="dim-differs-from-registered"),
        pytest.param(put("embedding_models.0.dim", "512"), id="dim-unreadable"),
    ],
)
def test_model_with_a_manifest_error_skips_the_dimension_check(model_change: Mutation) -> None:
    """차원이 등록된 값과 다르거나 읽을 수 없어 manifest.json의 오류가 난 모델은 그 벡터 파일의 값의
    수를 견주지 않는다. 오류는 manifest.json의 것뿐이다."""
    result = validate_draft(changed(model_change, edit_vector("a2", lambda values: values[:256])))

    assert result.errors, "오류가 하나도 없다"
    assert all(key == (MANIFEST, None) for key in error_keys(result)), result.errors


# --- TC-5.3.16 구간의 문자열 -------------------------------------------------------------


@pytest.mark.parametrize("character", UNSTORABLE_CHARACTERS)
@pytest.mark.parametrize(
    "rename_vector_row", [False, True], ids=["vector-row-as-before", "vector-row-renamed"]
)
def test_segment_id_that_cannot_be_stored_is_one_error_without_vector_errors(
    character: str, rename_vector_row: bool
) -> None:
    """TC-5.3.16: 구간의 id에 U+0000이나 짝이 없는 서로게이트가 있으면 그 줄의 오류 하나이고, 벡터
    파일의 오류가 따라 나오지 않는다. 벡터 파일이 그 구간을 옛 ID로 가리켜도, 같은 글자로 가리켜도
    같다(ADR-050)."""
    bad_id = f"a{character}1"
    mutations = [put_field("segments", 1, "id", bad_id)]
    if rename_vector_row:
        mutations.append(set_row_id("a1", bad_id))

    error = assert_single_error(validate_draft(changed(*mutations)), SEGMENTS, 1)

    assert "id" in error.reason


@pytest.mark.parametrize("character", UNSTORABLE_CHARACTERS)
def test_segment_tag_that_cannot_be_stored_is_one_error_on_tags(character: str) -> None:
    """TC-5.3.16: 구간의 tags에 U+0000이나 짝이 없는 서로게이트가 있으면 tags를 가리키는 오류
    하나다."""
    draft = changed(put_field("segments", 2, "tags", ["calm", f"앞{character}뒤"]))

    error = assert_single_error(validate_draft(draft), SEGMENTS, 2)

    assert "tags" in error.reason


def test_emoji_and_hangul_in_segment_text_are_kept_as_they_are() -> None:
    """TC-5.3.16: 구간의 id와 tags에 이모지와 한글을 넣으면 통과하고 글자가 그대로 담긴다."""
    segment_id = "구간-🎵-첫째"
    tags = ["잔잔함", "🌙 밤"]
    draft = changed(
        put_field("segments", 1, "id", segment_id),
        put_field("segments", 1, "tags", tags),
        set_row_id("a1", segment_id),
    )

    tracks = assert_passes(validate_draft(draft))

    segment = segment_of(tracks, segment_id)
    assert segment.tags == tuple(tags)
    assert segment_ids(tracks) == [[segment_id, "a2"], ["b1"], []]


# --- TC-5.3.17 구간이 없는 묶음 ----------------------------------------------------------


def test_bundle_whose_tracks_have_no_segments_passes() -> None:
    """TC-5.3.17: 곡은 셋이고 구간이 하나도 없으며 벡터 파일에 행이 없으면 통과하고, 세 곡 모두
    구간이 없다(ADR-060)."""
    draft = changed(set_lines("segments", []), clear_vectors())

    result = validate_draft(draft)

    tracks = assert_passes(result)
    assert [track_values(track) for track in tracks] == NORMAL_TRACK_VALUES
    assert [track.segments for track in tracks] == [(), (), ()]
    assert result.normalized_embeddings == ()


def test_vector_row_in_a_bundle_without_segments_is_one_vector_file_error() -> None:
    """TC-5.3.17: 구간이 하나도 없는데 벡터 파일에 행이 하나 있으면 벡터 파일의 오류 하나이고
    reason에 그 행의 ID가 있다."""
    draft = changed(
        set_lines("segments", []), clear_vectors(), add_row("a1", unit_vector(512, seed=1))
    )

    error = assert_single_error(validate_draft(draft), MUQ_VECTORS, None)

    assert "a1" in error.reason


def test_track_without_segments_beside_tracks_with_segments_passes() -> None:
    """구간이 없는 곡은 오류가 아니다. track_a의 구간만 남기면 track_b와 track_c는 구간이 없다."""
    draft = changed(set_lines("segments", normal_music_bundle().segments[:2]), remove_row("b1"))

    tracks = assert_passes(validate_draft(draft))

    assert segment_ids(tracks) == [["a1", "a2"], [], []]
    assert track_of(tracks, "track_b").segments == ()


# --- TC-5.3.14 순수 함수 -----------------------------------------------------------------


def forbid_io_clock_and_randomness(patch: pytest.MonkeyPatch) -> None:
    """파일, 소켓, 시각, 난수에 닿는 함수를 부르면 실패하는 가짜로 바꾼다."""
    forbid_files_clock_and_randomness(patch)
    for name in ("socket", "create_connection", "create_server", "getaddrinfo", "socketpair"):
        patch.setattr(socket, name, Forbidden(f"socket.{name}"))


def bundle_with_segment_trouble() -> MusicBundleDraft:
    """여러 파일에 오류, 정규화, 무시한 필드가 함께 있는 묶음(모델 둘)."""
    return changed_two_models(
        put("note", "a"),
        put("embedding_models.1.revision", 2),
        put_field("tracks", 1, "album", "b"),
        put_field("tracks", 2, "license", ""),
        put_field("tracks", 3, "duration_ms", 0),
        put_field("segments", 1, "zeta", 1),
        put_field("segments", 1, "alpha", 2),
        put_field("segments", 2, "valence", 1.5),
        put_field("segments", 3, "end_ms", 240001),
        edit_vector("a1", scaled(2.0)),
        edit_vector("b1", scaled(3.0)),
        add_row("ghost-b", unit_vector(512, seed=7)),
        add_row("ghost-a", unit_vector(512, seed=8)),
        edit_vector("a2", value_at(3, math.nan), file=RANDOM_VECTORS),
        edit_vector("b1", lambda values: values[:100], file=RANDOM_VECTORS),
        edit_vector("a1", scaled(0.5), file=RANDOM_VECTORS),
    )


def bundle_with_normalization() -> MusicBundleDraft:
    """오류 없이 정규화만 있는 묶음."""
    return changed_two_models(
        edit_vector("a1", scaled(2.0), file=RANDOM_VECTORS),
        edit_vector("b1", scaled(2.0), file=RANDOM_VECTORS),
    )


def reversed_lines(bundle: ReadBundle) -> ReadBundle:
    """JSONL 파일마다 줄 목록을 거꾸로 놓은 묶음. 줄 번호는 그대로다.

    검증이 받은 목록을 제자리에서 정렬하거나 고치면, 넘긴 묶음이 바뀐 것으로 드러난다.
    """
    return dataclasses.replace(
        bundle,
        jsonl_files={name: list(reversed(lines)) for name, lines in bundle.jsonl_files.items()},
    )


@pytest.mark.parametrize(
    "draft_factory",
    [
        pytest.param(bundle_with_segment_trouble, id="many-errors"),
        pytest.param(bundle_with_normalization, id="normalization"),
        pytest.param(bundle_with_unknown_fields, id="unknown-fields"),
        pytest.param(normal_music_bundle, id="normal"),
    ],
)
def test_validation_is_pure_and_repeatable(
    draft_factory: Callable[[], MusicBundleDraft], monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-5.3.14: 같은 묶음을 두 번 검증한 결과(오류의 목록과 순서, 무시한 필드, 정규화한 수,
    곡들)가 같고, 파일, 소켓, 시각, 난수를 쓰지 않는다. 넘긴 초안과 묶음, 이미 적재된 곡은 검증
    뒤에도 바뀌지 않는다.

    줄 목록과 이미 적재된 곡의 목록을 정렬되지 않은 순서로 넘겨, 받은 목록을 제자리에서 정렬하는
    구현을 걸러 낸다.
    """
    draft = draft_factory()
    draft_snapshot = copy.deepcopy(draft)
    bundle = reversed_lines(music_to_read_bundle(draft))
    bundle_snapshot = copy.deepcopy(bundle)
    loaded_tracks = [
        LoadedTrack(id="track_c", storage_key="audio/track_c.mp3"),
        LoadedTrack(id="track_a", storage_key="audio/track_a.mp3"),
        LoadedTrack(id="other_track", storage_key="audio/other.mp3"),
    ]
    loaded_snapshot = copy.deepcopy(loaded_tracks)

    with monkeypatch.context() as patch:
        forbid_io_clock_and_randomness(patch)
        # 전제: 가짜가 실제로 끼워졌다. 끼워지지 않았으면 아래 검사는 언제나 초록이다.
        with pytest.raises(AssertionError):
            open(os.devnull)
        with pytest.raises(AssertionError):
            socket.socket()
        first = validate(bundle, loaded=loaded_tracks)
        second = validate(bundle, loaded=loaded_tracks)

    assert first == second
    assert bundle == bundle_snapshot
    assert draft == draft_snapshot
    assert loaded_tracks == loaded_snapshot
    # 줄 목록의 순서와 관계없이 줄 번호의 순서로 검사한다.
    assert first == validate(music_to_read_bundle(draft), loaded=loaded_tracks)
    if draft_factory is bundle_with_segment_trouble:
        assert len(first.errors) >= 8, first.errors
        assert len(first.ignored_fields) >= 4, first.ignored_fields
        assert first.normalized_embeddings, first.normalized_embeddings
    if draft_factory is bundle_with_normalization:
        assert first.normalized_embeddings == (NormalizedEmbeddings(file=RANDOM_VECTORS, count=2),)
        assert first.tracks is not None
        # 결과의 벡터를 고쳐도 넘긴 묶음은 바뀌지 않는다. 받은 값을 그대로 담지 않고 복사했다.
        for track in first.tracks:
            for segment in track.segments:
                for values in segment.embeddings.values():
                    assert isinstance(values, list)
                    values[0] = 123.0
        assert bundle == bundle_snapshot


def as_json(result: MusicValidation) -> str:
    return json.dumps(
        {
            "errors": [[e.file, e.line_no, e.reason] for e in result.errors],
            "ignored": [[f.file, f.field] for f in result.ignored_fields],
            "normalized": [[n.file, n.count] for n in result.normalized_embeddings],
        }
    )


def test_results_come_out_in_the_same_order_whatever_the_hash_seed() -> None:
    """같은 입력에는 다른 프로세스에서도 오류, 무시한 필드, 정규화한 수의 순서까지 같다."""
    script = (
        "from tests.admin.test_music_validation_segments import (\n"
        "    as_json, bundle_with_segment_trouble\n"
        ")\n"
        "from tests.admin.test_music_validation import validate_draft\n"
        "print(as_json(validate_draft(bundle_with_segment_trouble())))\n"
    )
    outputs = []
    for seed in ("1", "2"):
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=REPO_ROOT,
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        outputs.append(json.loads(completed.stdout))

    here = json.loads(as_json(validate_draft(bundle_with_segment_trouble())))
    assert len(here["errors"]) >= 8, here
    assert len(here["ignored"]) >= 4, here
    assert here["normalized"], here
    assert outputs == [here, here]


# --- TC-5.3.3 의존 방향 ------------------------------------------------------------------

VALIDATION_FILES = [
    pytest.param(VALIDATION_PATH, id="validation"),
    pytest.param(MUSIC_VALIDATION_PATH, id="music_validation"),
    pytest.param(COMMON_PATH, id="validation_common"),
]
FORBIDDEN_MODULES = ("sqlalchemy", "pyarrow", "app.adapters", "app.books", "app.music")


def is_under(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


@pytest.mark.parametrize(
    ("module", "package", "expected"),
    [
        ("app.admin.validation", "app.admin.validation", True),
        ("app.admin.validation.validate_book_bundle", "app.admin.validation", True),
        ("app.admin.validation_common", "app.admin.validation", False),
        ("app.admin.validation_common.STRING", "app.admin.validation", False),
        ("sqlalchemy.orm", "sqlalchemy", True),
        ("app.musicology", "app.music", False),
    ],
)
def test_is_under_detector(module: str, package: str, expected: bool) -> None:
    # 아래 검사가 이 판정에 기대므로, 판정이 틀리면 금지된 import가 있어도 초록이 된다.
    assert is_under(module, package) is expected


@pytest.mark.parametrize("path", VALIDATION_FILES)
def test_validation_files_import_no_database_parquet_adapter_or_feature_folder(path: Any) -> None:
    """TC-5.3.3: 세 파일 모두 sqlalchemy, pyarrow, app.adapters, app.books, app.music을 import하지
    않는다(ADR-048, ADR-066)."""
    modules = imported_modules(path)
    # 전제: 훑는 방법이 맞다. 세 파일 모두 포트를 import한다.
    assert "app.core.ports" in modules

    found = sorted(
        module for module in modules if any(is_under(module, each) for each in FORBIDDEN_MODULES)
    )
    assert found == []


def test_music_validation_does_not_import_the_book_validation() -> None:
    """TC-5.3.3: app/admin/music_validation.py는 app/admin/validation.py를 import하지 않는다."""
    modules = imported_modules(MUSIC_VALIDATION_PATH)

    assert [module for module in modules if is_under(module, "app.admin.validation")] == []


@pytest.mark.parametrize(
    "path",
    [
        pytest.param(VALIDATION_PATH, id="validation"),
        pytest.param(MUSIC_VALIDATION_PATH, id="music_validation"),
    ],
)
def test_both_validations_import_the_common_module(path: Any) -> None:
    """TC-5.3.3: 책 묶음의 검증과 음악 묶음의 검증이 모두 공통 모듈을 import한다."""
    assert "app.admin.validation_common" in imported_modules(path)


def test_music_validation_has_no_copy_of_the_shared_rules() -> None:
    """TC-5.3.3: 평가 라벨, 벡터의 값과 정규화, 저장할 수 없는 글자를 검사하는 함수와 그 규칙의 값은
    음악 검증에 다시 정의되어 있지 않다. 이름을 바꿔 복사한 것도 찾는다(벡터의 길이를 구하는 math,
    gems의 값, 저장할 수 없는 글자의 정규식)."""
    defined = defined_names(MUSIC_VALIDATION_PATH)
    strings = code_strings(MUSIC_VALIDATION_PATH)

    assert defined.isdisjoint(SHARED_RULE_FUNCTIONS | SHARED_RULE_CONSTANTS), defined & (
        SHARED_RULE_FUNCTIONS | SHARED_RULE_CONSTANTS
    )
    assert defined_names(COMMON_PATH) & defined - {"init__"} == set()
    assert "math" not in imported_modules(MUSIC_VALIDATION_PATH)
    assert set(strings).isdisjoint(GEMS_DIMENSIONS)
    assert [
        text for text in strings if any(piece in text for piece in UNSTORABLE_PATTERN_PIECES)
    ] == []
