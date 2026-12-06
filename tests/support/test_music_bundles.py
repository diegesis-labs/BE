"""음악 묶음의 테스트 도우미(tests/support/music_bundles.py)가 지키는 약속의 테스트.

어댑터, 검증, service, router의 테스트는 이 도우미가 만든 "정상 묶음"과 "옛 묶음"을 한 곳씩 바꿔
쓴다. 도우미가 docs/backlog/epic-5/testcase.md 머리의 두 묶음과 다르면, 그 테스트들이 문서와 다른
묶음을 시험하거나 틀린 구현을 통과시킨다.

그래서 이 파일의 기대값은 도우미의 상수를 가져오지 않고 testcase.md에 적힌 값을 그대로 적는다.
"""

import io
import json
import math
import zipfile
from array import array
from collections.abc import Iterable
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.core.ports import BundleError, JsonLine, VectorRow
from tests.support.music import normal_tracks, old_tracks
from tests.support.music_bundles import (
    SEGMENTS_FILE,
    TRACKS_FILE,
    music_to_read_bundle,
    music_to_zip_bytes,
    normal_audio_keys,
    normal_music_bundle,
    old_music_bundle,
    segment_vector_file_name,
)

MUQ_FILE = "segment_embeddings.muq-mulan.parquet"
TEST_MODEL_FILE = "segment_embeddings.test-model.parquet"

# testcase.md 머리의 "정상 묶음"의 manifest.json.
NORMAL_MANIFEST = {
    "bundle_type": "music",
    "schema_version_no": 1,
    "created_at": "2026-12-10T09:00:00Z",
    "embedding_models": [{"name": "muq-mulan", "dim": 512}],
    "files": {
        "tracks": "tracks.jsonl",
        "segments": "segments.jsonl",
        "embeddings": {"muq-mulan": MUQ_FILE},
    },
}

# testcase.md 머리의 "정상 묶음"의 tracks.jsonl. n번째 항목이 n번째 줄이다.
NORMAL_TRACKS = [
    {
        "id": "track_a",
        "title": "Quiet Streets",
        "artist": "Example Artist",
        "duration_ms": 180000,
        "audio_file": "track_a.mp3",
        "license": "CC BY 4.0",
        "attribution": "Quiet Streets by Example Artist, CC BY 4.0",
    },
    {
        "id": "track_b",
        "title": "Moonlight Sonata",
        "artist": "Example Pianist",
        "duration_ms": 240000,
        "audio_file": "track_b.mp3",
        "license": "Public Domain",
        "attribution": "Moonlight Sonata, performed by Example Pianist",
    },
    {
        "id": "track_c",
        "title": "Empty Room",
        "artist": "Example Artist",
        "duration_ms": 60000,
        "audio_file": "track_c.mp3",
        "license": "CC0 1.0",
        "attribution": "Empty Room by Example Artist",
    },
]

# testcase.md 머리의 "정상 묶음"의 segments.jsonl. 평가 라벨이 없는 구간은 그 필드를 적지 않는다.
NORMAL_SEGMENTS = [
    {"id": "a1", "track_id": "track_a", "start_ms": 0, "end_ms": 40000},
    {
        "id": "a2",
        "track_id": "track_a",
        "start_ms": 40000,
        "end_ms": 95000,
        "valence": 0.25,
        "arousal": -0.5,
        "tags": ["calm", "soft"],
        "gems": ["peacefulness"],
    },
    {"id": "b1", "track_id": "track_b", "start_ms": 10000, "end_ms": 70000},
]

# testcase.md 머리의 "옛 묶음". track_a 하나이며, 제목과 길이만 정상 묶음의 track_a와 다르다.
OLD_TRACKS = [
    {
        "id": "track_a",
        "title": "Quiet Streets (draft)",
        "artist": "Example Artist",
        "duration_ms": 170000,
        "audio_file": "track_a.mp3",
        "license": "CC BY 4.0",
        "attribution": "Quiet Streets by Example Artist, CC BY 4.0",
    },
]
OLD_SEGMENTS = [
    {"id": "old1", "track_id": "track_a", "start_ms": 0, "end_ms": 30000},
    {"id": "old2", "track_id": "track_a", "start_ms": 30000, "end_ms": 60000},
    {"id": "old3", "track_id": "track_a", "start_ms": 100000, "end_ms": 170000},
]


def length(values: Iterable[float]) -> float:
    return math.sqrt(math.fsum(value * value for value in values))


def is_float32(value: float) -> bool:
    """32비트 실수로 바꿔도 값이 그대로인가. 벡터 파일에 32비트로 써도 값이 그대로라는 뜻이다."""
    return array("f", [value])[0] == value


def assert_unit_float32_vectors(rows: list[tuple[Any, list[Any]]], dim: int) -> None:
    for _, values in rows:
        assert len(values) == dim
        assert all(type(value) is float and is_float32(value) for value in values)
        assert length(values) == pytest.approx(1.0, abs=1e-6)
    # 구간마다 벡터가 달라서, 저장된 벡터가 어느 구간의 것인지 가려낼 수 있다.
    assert len({tuple(values) for _, values in rows}) == len(rows)


# --- segment_vector_file_name ----------------------------------------------------


def test_segment_vector_file_name_follows_the_contract() -> None:
    """docs/AI_CONTRACT.md 3.4절의 `segment_embeddings.<모델 이름>.parquet`다."""
    assert segment_vector_file_name("muq-mulan") == MUQ_FILE
    assert segment_vector_file_name("test-model") == TEST_MODEL_FILE
    assert (TRACKS_FILE, SEGMENTS_FILE) == ("tracks.jsonl", "segments.jsonl")


# --- normal_music_bundle: testcase.md의 "정상 묶음" ------------------------------


def test_normal_music_bundle_manifest_is_the_testcase_manifest() -> None:
    assert normal_music_bundle().manifest == NORMAL_MANIFEST


def test_normal_music_bundle_has_the_three_tracks_of_the_testcase() -> None:
    assert normal_music_bundle().tracks == NORMAL_TRACKS


def test_normal_music_bundle_has_the_three_segments_and_none_for_track_c() -> None:
    segments = normal_music_bundle().segments

    assert segments == NORMAL_SEGMENTS
    # track_c에는 구간이 없다. 구간이 없는 곡을 받는지 보는 케이스가 이것에 기댄다.
    assert [segment["track_id"] for segment in segments] == ["track_a", "track_a", "track_b"]
    # 평가 라벨이 없는 구간은 라벨의 키가 아예 없다(null로 적지 않는다).
    assert set(segments[0]) == {"id", "track_id", "start_ms", "end_ms"}
    assert set(segments[2]) == {"id", "track_id", "start_ms", "end_ms"}


def test_normal_music_bundle_has_one_unit_float32_vector_of_512_per_segment() -> None:
    vectors = normal_music_bundle().vectors

    assert list(vectors) == [MUQ_FILE]
    assert [row_id for row_id, _ in vectors[MUQ_FILE]] == ["a1", "a2", "b1"]
    assert_unit_float32_vectors(vectors[MUQ_FILE], 512)


def test_normal_music_bundle_builds_models_files_and_vectors_for_given_models() -> None:
    draft = normal_music_bundle((("muq-mulan", 512), ("test-model", 4)))

    assert draft.manifest["embedding_models"] == [
        {"name": "muq-mulan", "dim": 512},
        {"name": "test-model", "dim": 4},
    ]
    assert draft.manifest["files"]["embeddings"] == {
        "muq-mulan": MUQ_FILE,
        "test-model": TEST_MODEL_FILE,
    }
    assert list(draft.vectors) == [MUQ_FILE, TEST_MODEL_FILE]
    for file, dim in [(MUQ_FILE, 512), (TEST_MODEL_FILE, 4)]:
        assert [row_id for row_id, _ in draft.vectors[file]] == ["a1", "a2", "b1"]
        assert_unit_float32_vectors(draft.vectors[file], dim)
    # 모델이 달라도 바뀌지 않는 부분은 정상 묶음 그대로다.
    plain = normal_music_bundle()
    assert (draft.tracks, draft.segments) == (plain.tracks, plain.segments)
    assert draft.vectors[MUQ_FILE] == plain.vectors[MUQ_FILE]


def test_normal_music_bundle_vectors_are_the_vectors_of_normal_tracks() -> None:
    """정상 묶음의 벡터는 tests/support/music.py의 normal_tracks()의 같은 구간의 벡터와 같다.

    그래서 정상 묶음을 검증한 곡과 저장소의 테스트가 쓰는 곡이 같은 값을 가리킨다.
    """
    expected = {
        segment.external_id: segment.embeddings["muq-mulan"]
        for track in normal_tracks()
        for segment in track.segments
    }

    assert dict(normal_music_bundle().vectors[MUQ_FILE]) == expected


def test_normal_music_bundle_returns_independent_objects_on_each_call() -> None:
    first = normal_music_bundle()
    second = normal_music_bundle()

    first.manifest["files"]["embeddings"]["muq-mulan"] = "other.parquet"
    first.manifest["embedding_models"][0]["dim"] = 4
    first.tracks[0]["title"] = "바뀐 제목"
    first.tracks.append({"id": "track_d"})
    first.segments[1]["tags"].append("loud")
    first.segments[1]["gems"].clear()
    first.segments.pop()
    first.vectors[MUQ_FILE][0][1][0] = 2.0

    assert second.manifest == NORMAL_MANIFEST
    assert second.tracks == NORMAL_TRACKS
    assert second.segments == NORMAL_SEGMENTS
    assert second.vectors[MUQ_FILE][0][1][0] != 2.0
    assert second == normal_music_bundle()


# --- old_music_bundle: testcase.md의 "옛 묶음" ----------------------------------


def test_old_music_bundle_is_the_testcase_old_bundle() -> None:
    draft = old_music_bundle()

    assert draft.manifest == NORMAL_MANIFEST
    assert draft.tracks == OLD_TRACKS
    assert draft.segments == OLD_SEGMENTS
    assert list(draft.vectors) == [MUQ_FILE]
    assert [row_id for row_id, _ in draft.vectors[MUQ_FILE]] == ["old1", "old2", "old3"]
    assert_unit_float32_vectors(draft.vectors[MUQ_FILE], 512)
    # 옛 묶음의 벡터는 정상 묶음의 어느 벡터와도 다르다.
    normal_values = {tuple(values) for _, values in normal_music_bundle().vectors[MUQ_FILE]}
    assert all(tuple(values) not in normal_values for _, values in draft.vectors[MUQ_FILE])


def test_old_music_bundle_vectors_are_the_vectors_of_old_tracks() -> None:
    expected = {
        segment.external_id: segment.embeddings["muq-mulan"]
        for track in old_tracks()
        for segment in track.segments
    }

    assert dict(old_music_bundle().vectors[MUQ_FILE]) == expected


def test_old_music_bundle_returns_independent_objects_on_each_call() -> None:
    first = old_music_bundle()
    second = old_music_bundle()

    first.manifest["files"]["tracks"] = "other.jsonl"
    first.tracks[0]["duration_ms"] = 1
    first.segments[0]["end_ms"] = 1
    first.vectors[MUQ_FILE][0][1][0] = 2.0

    assert second.manifest == NORMAL_MANIFEST
    assert second.tracks == OLD_TRACKS
    assert second.segments == OLD_SEGMENTS
    assert second == old_music_bundle()


# --- normal_audio_keys -----------------------------------------------------------


def test_normal_audio_keys_are_the_keys_the_fake_storage_has() -> None:
    keys = normal_audio_keys()

    assert keys == {"audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"}
    keys.discard("audio/track_a.mp3")
    assert normal_audio_keys() == {"audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"}


# --- music_to_read_bundle --------------------------------------------------------


def test_music_to_read_bundle_is_read_without_errors_and_numbers_lines_from_1() -> None:
    draft = normal_music_bundle()

    read = music_to_read_bundle(draft)

    assert read.manifest_read is True
    assert read.manifest == NORMAL_MANIFEST
    assert list(read.errors) == []
    assert set(read.jsonl_files) == {"tracks.jsonl", "segments.jsonl"}
    assert list(read.jsonl_files["tracks.jsonl"]) == [
        JsonLine(line_no=1, value=NORMAL_TRACKS[0]),
        JsonLine(line_no=2, value=NORMAL_TRACKS[1]),
        JsonLine(line_no=3, value=NORMAL_TRACKS[2]),
    ]
    assert list(read.jsonl_files["segments.jsonl"]) == [
        JsonLine(line_no=1, value=NORMAL_SEGMENTS[0]),
        JsonLine(line_no=2, value=NORMAL_SEGMENTS[1]),
        JsonLine(line_no=3, value=NORMAL_SEGMENTS[2]),
    ]
    assert set(read.vector_files) == {MUQ_FILE}
    assert list(read.vector_files[MUQ_FILE]) == [
        VectorRow(id=row_id, embedding=values) for row_id, values in draft.vectors[MUQ_FILE]
    ]


def test_music_to_read_bundle_carries_given_errors() -> None:
    errors = [BundleError(file="segments.jsonl", reason="JSON으로 읽을 수 없습니다.", line_no=2)]

    read = music_to_read_bundle(normal_music_bundle(), errors=errors)

    assert list(read.errors) == errors


def test_music_to_read_bundle_names_files_as_written_in_manifest() -> None:
    draft = normal_music_bundle()
    draft.manifest["files"]["tracks"] = "songs.jsonl"
    draft.manifest["files"]["segments"] = "구간.jsonl"

    read = music_to_read_bundle(draft)

    assert set(read.jsonl_files) == {"songs.jsonl", "구간.jsonl"}
    assert [line.value for line in read.jsonl_files["songs.jsonl"]] == NORMAL_TRACKS
    assert [line.value for line in read.jsonl_files["구간.jsonl"]] == NORMAL_SEGMENTS


def test_music_to_read_bundle_falls_back_to_default_names_without_usable_names() -> None:
    draft = normal_music_bundle()
    draft.manifest["files"].update(tracks=7, segments=None)

    assert set(music_to_read_bundle(draft).jsonl_files) == {"tracks.jsonl", "segments.jsonl"}

    draft.manifest = [draft.manifest]

    assert set(music_to_read_bundle(draft).jsonl_files) == {"tracks.jsonl", "segments.jsonl"}


def test_music_to_read_bundle_is_a_snapshot_not_affected_by_later_changes_to_the_draft() -> None:
    draft = normal_music_bundle()
    read = music_to_read_bundle(draft)

    draft.manifest["created_at"] = "2027-01-01T00:00:00Z"
    draft.tracks[0]["title"] = "바뀐 제목"
    draft.segments[1]["tags"].append("loud")
    draft.vectors[MUQ_FILE][0][1][0] = 2.0

    assert read == music_to_read_bundle(normal_music_bundle())


# --- music_to_zip_bytes ----------------------------------------------------------
#
# 어댑터의 테스트가 이 zip을 읽어 "넣은 값 그대로 읽힌다"를 확인한다. 그래서 여기서는 어댑터를 쓰지
# 않고 zipfile, json, pyarrow로 직접 열어 본다.


def zip_infos(data: bytes) -> list[zipfile.ZipInfo]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.infolist()


def zip_entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def jsonl_values(content: bytes) -> list[Any]:
    text = content.decode("utf-8")
    assert text.endswith("\n")
    return [json.loads(line) for line in text.split("\n")[:-1]]


def parquet_table(content: bytes) -> pa.Table:
    return pq.read_table(pa.BufferReader(content))


def test_music_to_zip_bytes_puts_manifest_jsonl_and_parquet_files_at_the_top() -> None:
    draft = normal_music_bundle()

    data = music_to_zip_bytes(draft)
    entries = zip_entries(data)

    assert list(entries) == ["manifest.json", "tracks.jsonl", "segments.jsonl", MUQ_FILE]
    assert json.loads(entries["manifest.json"].decode("utf-8")) == NORMAL_MANIFEST
    assert jsonl_values(entries["tracks.jsonl"]) == NORMAL_TRACKS
    assert jsonl_values(entries["segments.jsonl"]) == NORMAL_SEGMENTS
    # 한 줄에 JSON 하나다.
    assert len(entries["tracks.jsonl"].decode("utf-8").split("\n")) == 4
    assert all(info.compress_type == zipfile.ZIP_DEFLATED for info in zip_infos(data))


def test_music_to_zip_bytes_writes_vectors_as_string_ids_and_float32_lists_by_default() -> None:
    draft = normal_music_bundle()

    table = parquet_table(zip_entries(music_to_zip_bytes(draft))[MUQ_FILE])

    assert table.column_names == ["id", "embedding"]
    assert table.schema.field("id").type == pa.string()
    assert table.schema.field("embedding").type == pa.list_(pa.float32())
    assert table.column("id").to_pylist() == ["a1", "a2", "b1"]
    assert table.column("embedding").to_pylist() == [v for _, v in draft.vectors[MUQ_FILE]]


def test_music_to_zip_bytes_writes_float64_lists_when_asked() -> None:
    draft = normal_music_bundle()

    data = music_to_zip_bytes(draft, float_type="float64")
    table = parquet_table(zip_entries(data)[MUQ_FILE])

    assert table.schema.field("embedding").type == pa.list_(pa.float64())
    assert table.column("embedding").to_pylist() == [v for _, v in draft.vectors[MUQ_FILE]]


def test_music_to_zip_bytes_names_files_as_written_in_manifest() -> None:
    draft = normal_music_bundle()
    draft.manifest["files"]["tracks"] = "songs.jsonl"
    draft.manifest["files"]["segments"] = "구간.jsonl"
    draft.vectors = {"vectors.bin": draft.vectors[MUQ_FILE]}

    entries = zip_entries(music_to_zip_bytes(draft))

    assert list(entries) == ["manifest.json", "songs.jsonl", "구간.jsonl", "vectors.bin"]


def test_music_to_zip_bytes_replaces_removes_and_adds_entries() -> None:
    entries = zip_entries(
        music_to_zip_bytes(
            normal_music_bundle(),
            overrides={"segments.jsonl": None, MUQ_FILE: b"\x00\xff"},
            extra={"../evil.txt": b"a"},
        )
    )

    assert list(entries) == ["manifest.json", "tracks.jsonl", MUQ_FILE, "../evil.txt"]
    assert entries[MUQ_FILE] == b"\x00\xff"
    assert entries["../evil.txt"] == b"a"


def test_music_to_zip_bytes_refuses_overrides_of_absent_entries_and_extra_of_present_ones() -> None:
    """이름을 잘못 적은 바꿔 끼우기가 아무 일도 하지 않은 채 지나가지 않는다."""
    with pytest.raises(KeyError):
        music_to_zip_bytes(normal_music_bundle(), overrides={"segment.jsonl": None})
    with pytest.raises(ValueError):
        music_to_zip_bytes(normal_music_bundle(), extra={"tracks.jsonl": b""})


def test_music_to_zip_bytes_refuses_nan_in_json_files() -> None:
    draft = normal_music_bundle()
    draft.segments[0]["valence"] = math.nan

    with pytest.raises(ValueError):
        music_to_zip_bytes(draft)


def test_music_to_zip_bytes_does_not_change_the_draft() -> None:
    draft = normal_music_bundle()

    music_to_zip_bytes(draft, overrides={"tracks.jsonl": None}, extra={"x.txt": b"x"})

    assert draft == normal_music_bundle()
