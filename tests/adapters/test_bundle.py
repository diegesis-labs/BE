"""묶음을 읽는 zip 어댑터의 테스트 (TC-3.2.1 ~ TC-3.2.9, TC-5.3.1, TC-5.3.2, ADR-045, ADR-046,
ADR-048).

묶음은 모두 테스트 안에서 만든다(E3 "못 박을 것"). 정상 묶음은 tests/support/bundles.py의
normal_bundle()이고, to_zip_bytes()로 zip의 바이트로 바꾼다. 각 케이스는 적힌 곳만 바꾼다.

"오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다
(testcase.md 머리). reason은 글자 그대로 견주지 않는다.
"""

import builtins
import bz2
import io
import json
import os
import shutil
import struct
import tempfile
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import pytest

import app.adapters.bundle as bundle_module
from app.adapters.bundle import ZipBundleReader, _unique_names
from app.core.config import get_settings
from app.core.ports import JsonLine, ReadBundle, VectorRow
from tests.support.bundles import normal_bundle, to_read_bundle, to_zip_bytes
from tests.support.music_bundles import (
    music_to_read_bundle,
    music_to_zip_bytes,
    normal_music_bundle,
)

# 1MB는 1024×1024바이트다(docs/CONFIGURATION.md 3.6절). 값을 계산하지 않고 글자로 적는다.
ONE_MB = 1_048_576
# 정상 묶음을 읽는 테스트에서 쓰는 넉넉한 상한.
GENEROUS_LIMIT = 100 * ONE_MB

MANIFEST = "manifest.json"
SENTENCES = "sentences.jsonl"
SCENES = "scenes.jsonl"
VECTORS = "scene_embeddings.muq-mulan.parquet"


def read(data: bytes, *, limit: int = GENEROUS_LIMIT) -> ReadBundle:
    return ZipBundleReader(max_uncompressed_bytes=limit).read(data)


def error_keys(bundle: ReadBundle) -> list[tuple[str, int | None]]:
    """오류마다 (file, line_no). reason은 글자 그대로 견주지 않는다."""
    return [(error.file, error.line_no) for error in bundle.errors]


def jsonl_bytes(values: list[Any]) -> bytes:
    return "".join(json.dumps(value, ensure_ascii=False) + "\n" for value in values).encode()


def parquet_bytes(columns: dict[str, pa.Array]) -> bytes:
    """주어진 열로 Parquet 파일의 바이트를 만든다. 정상 묶음과 다른 모양의 벡터 파일에 쓴다."""
    sink = pa.BufferOutputStream()
    pq.write_table(pa.table(columns), sink)
    return sink.getvalue().to_pybytes()


def normal_vector_columns() -> tuple[list[Any], list[list[Any]]]:
    rows = normal_bundle().vectors[VECTORS]
    return [row_id for row_id, _ in rows], [values for _, values in rows]


def assert_unread_bundle(bundle: ReadBundle) -> None:
    """묶음 전체를 읽지 못했다. manifest도 파일도 읽은 것이 없다."""
    assert bundle.manifest_read is False
    assert bundle.manifest is None
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


# --- TC-3.2.1 정상 묶음 ----------------------------------------------------------


def test_normal_bundle_is_read_without_errors_as_put_in() -> None:
    """TC-3.2.1: manifest, 문장 10줄(1~10), 장면 3줄, 벡터 3행(id와 실수 512개)이 넣은 그대로다."""
    draft = normal_bundle()

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest_read is True
    assert bundle.manifest == draft.manifest
    assert set(bundle.jsonl_files) == {SENTENCES, SCENES}
    assert [line.line_no for line in bundle.jsonl_files[SENTENCES]] == list(range(1, 11))
    assert [line.value for line in bundle.jsonl_files[SENTENCES]] == draft.sentences
    assert [line.line_no for line in bundle.jsonl_files[SCENES]] == [1, 2, 3]
    assert [line.value for line in bundle.jsonl_files[SCENES]] == draft.scenes
    assert set(bundle.vector_files) == {VECTORS}
    rows = bundle.vector_files[VECTORS]
    assert [row.id for row in rows] == ["s1", "s2", "s3"]
    for row, (_, values) in zip(rows, draft.vectors[VECTORS], strict=True):
        assert row.embedding is not None
        assert len(row.embedding) == 512
        assert all(type(value) is float for value in row.embedding)
        assert list(row.embedding) == values
    # 위의 하나하나를 모아, 오류 없이 읽힌 정상 묶음(to_read_bundle)과 통째로 같다.
    assert bundle == to_read_bundle(draft)


def test_reads_files_under_the_names_written_in_manifest() -> None:
    """파일의 이름은 정해져 있지 않다. manifest.json의 files에 적힌 이름 그대로 찾고 키로 쓴다.

    폴더를 포함한 이름만은 받지 않는다(TC-3.2.13).
    """
    draft = normal_bundle()
    draft.manifest["files"] = {
        "sentences": "lines.jsonl",
        "scenes": "장면.jsonl",
        "embeddings": {"muq-mulan": "vectors.bin"},
    }
    draft.vectors = {"vectors.bin": draft.vectors[VECTORS]}

    bundle = read(to_zip_bytes(draft))

    assert bundle == to_read_bundle(draft)
    assert set(bundle.jsonl_files) == {"lines.jsonl", "장면.jsonl"}
    assert set(bundle.vector_files) == {"vectors.bin"}


def test_does_not_read_files_that_manifest_does_not_name() -> None:
    """manifest.json에 적히지 않은 파일은 읽지 않으며, 그 파일이 무엇이든 오류도 아니다."""
    bundle = read(
        to_zip_bytes(
            normal_bundle(),
            extra={"notes.jsonl": b"{not json\n", "other.parquet": b"not parquet"},
        )
    )

    assert bundle.errors == []
    assert set(bundle.jsonl_files) == {SENTENCES, SCENES}
    assert set(bundle.vector_files) == {VECTORS}


def test_reads_vector_files_of_every_model_in_manifest() -> None:
    draft = normal_bundle(models=(("muq-mulan", 512), ("test-random", 512)))

    bundle = read(to_zip_bytes(draft))

    assert bundle == to_read_bundle(draft)
    assert set(bundle.vector_files) == {VECTORS, "scene_embeddings.test-random.parquet"}


def test_does_not_check_the_spec() -> None:
    """규격(필수 필드, 값의 타입과 범위, 참조, 벡터의 차원)은 검증의 일이며 보지 않는다(ADR-048)."""
    draft = normal_bundle()
    draft.manifest["bundle_type"] = "music"
    draft.manifest["schema_version_no"] = 99
    draft.manifest["embedding_models"] = [{"name": "MuQ-MuLan ", "dim": 3}]
    del draft.manifest["book"]
    draft.sentences[0] = {"idx": "zero"}
    draft.sentences[1] = [1, 2, 3]
    draft.scenes[0] = {"id": "nowhere", "start_sentence_idx": 99, "end_sentence_idx": -1}
    draft.vectors[VECTORS] = [("no-such-scene", [0.0, 0.0]), ("s1", [float("nan")] * 4)]

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest == draft.manifest
    assert bundle.jsonl_files[SENTENCES][0] == JsonLine(line_no=1, value={"idx": "zero"})
    assert bundle.jsonl_files[SENTENCES][1] == JsonLine(line_no=2, value=[1, 2, 3])
    rows = bundle.vector_files[VECTORS]
    assert [row.id for row in rows] == ["no-such-scene", "s1"]
    assert rows[0].embedding is not None
    assert rows[1].embedding is not None
    assert list(rows[0].embedding) == [0.0, 0.0]
    assert len(rows[1].embedding) == 4


# --- TC-3.2.2 zip으로 읽을 수 없는 바이트 ------------------------------------------


def truncated_zip() -> bytes:
    data = to_zip_bytes(normal_bundle())
    return data[: len(data) // 2]


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        # 난수 모듈을 쓰지 않고 정해진 바이트로 만든다.
        pytest.param(bytes(range(256)) * 16, id="arbitrary-bytes"),
        pytest.param(b"PK\x03\x04" + bytes(range(100)), id="zip-signature-then-garbage"),
        pytest.param(truncated_zip(), id="truncated-zip"),
    ],
)
def test_bytes_that_are_not_a_zip_give_one_bundle_error(data: bytes) -> None:
    """TC-3.2.2: 예외가 나오지 않고 file이 빈 문자열인 오류 하나가 나온다."""
    bundle = read(data)

    assert error_keys(bundle) == [("", None)]
    assert "zip" in bundle.errors[0].reason
    assert_unread_bundle(bundle)


# --- TC-3.2.3 푼 크기의 상한 ------------------------------------------------------


def declared_total(data: bytes) -> int:
    """zip의 목차에 적힌, 항목들을 푼 크기의 합."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return sum(info.file_size for info in archive.infolist())


def bundle_with_total_size(total: int) -> bytes:
    """정상 묶음에 0으로 채운 파일을 더해, 푼 크기의 합이 정확히 total바이트인 zip을 만든다."""
    base = declared_total(to_zip_bytes(normal_bundle()))
    data = to_zip_bytes(normal_bundle(), extra={"padding.bin": b"\0" * (total - base)})
    assert declared_total(data) == total
    return data


@pytest.fixture
def entry_open_counter(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """zip 안의 항목을 여는 함수(ZipFile.open, ZipFile.read)가 불릴 때마다 그 이름을 남긴다.

    원래 함수는 그대로 부르므로 읽기는 평소처럼 된다. zip을 만들 때(writestr)도 open이 불리므로,
    테스트는 zip을 만든 뒤 읽기 직전에 목록을 비운다.
    """
    calls: list[str] = []
    original_open = zipfile.ZipFile.open
    original_read = zipfile.ZipFile.read

    def counting_open(self: zipfile.ZipFile, name: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append("open")
        return original_open(self, name, *args, **kwargs)

    def counting_read(self: zipfile.ZipFile, name: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append("read")
        return original_read(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", counting_open)
    monkeypatch.setattr(zipfile.ZipFile, "read", counting_read)
    return calls


def test_total_uncompressed_size_equal_to_the_limit_is_accepted(
    entry_open_counter: list[str],
) -> None:
    """TC-3.2.3: 푼 크기의 합이 상한(1MB = 1,048,576바이트)과 같으면 받는다."""
    data = bundle_with_total_size(ONE_MB)
    # 0으로 채운 파일은 아주 작게 압축된다. 압축된 크기로 판정하면 아래의 1바이트 초과를 받는다.
    assert len(data) < ONE_MB // 10
    entry_open_counter.clear()

    bundle = read(data, limit=ONE_MB)

    assert bundle.errors == []
    assert bundle == to_read_bundle(normal_bundle())
    # 전제: 세는 가짜가 실제로 불린다. 아니면 아래 테스트의 "한 번도 불리지 않음"은 언제나 참이다.
    assert entry_open_counter != []


def test_total_uncompressed_size_over_the_limit_by_one_byte_is_rejected_before_opening(
    entry_open_counter: list[str],
) -> None:
    """TC-3.2.3: 1바이트라도 넘으면 file이 빈 문자열인 오류 하나이고, 어떤 항목도 열지 않는다."""
    data = bundle_with_total_size(ONE_MB + 1)
    assert len(data) < ONE_MB // 10
    entry_open_counter.clear()

    bundle = read(data, limit=ONE_MB)

    assert error_keys(bundle) == [("", None)]
    assert_unread_bundle(bundle)
    assert entry_open_counter == []


def test_size_check_counts_every_entry_even_the_ones_manifest_does_not_name(
    entry_open_counter: list[str],
) -> None:
    """푼 크기는 manifest.json에 적힌 파일만이 아니라 zip 안의 모든 항목을 더한다."""
    data = to_zip_bytes(normal_bundle(), extra={"unnamed.bin": b"\0" * (ONE_MB + 1)})
    entry_open_counter.clear()

    bundle = read(data, limit=ONE_MB)

    assert error_keys(bundle) == [("", None)]
    assert entry_open_counter == []


def test_size_check_counts_entries_inside_folders(entry_open_counter: list[str]) -> None:
    """폴더 안의 항목도 푼 크기에 더한다. 그 항목 때문에 상한을 1바이트 넘어도 어떤 항목도 열지
    않는다(2차 리뷰 TST-4).

    최상위의 항목만 더하면, manifest.json이 폴더 안의 큰 항목을 가리킬 때 상한을 넘는 크기가
    메모리로 읽힌다.
    """
    base = declared_total(to_zip_bytes(normal_bundle()))
    data = to_zip_bytes(normal_bundle(), extra={"folder/padding.bin": b"\0" * (ONE_MB + 1 - base)})
    assert declared_total(data) == ONE_MB + 1
    entry_open_counter.clear()

    bundle = read(data, limit=ONE_MB)

    assert error_keys(bundle) == [("", None)]
    assert_unread_bundle(bundle)
    assert entry_open_counter == []


def patch_declared_size(data: bytes, name: str, size: int) -> bytes:
    """zip의 목차(central directory)에서 name 항목의 푼 크기를 size로 바꿔 적는다.

    목차의 항목은 `PK\\x01\\x02`로 시작하고, 24바이트 뒤에 푼 크기(4바이트), 28바이트 뒤에 이름의
    길이(2바이트), 46바이트 뒤에 이름이 온다.
    """
    encoded = name.encode()
    start = 0
    while (start := data.find(b"PK\x01\x02", start)) != -1:
        (name_length,) = struct.unpack_from("<H", data, start + 28)
        if data[start + 46 : start + 46 + name_length] == encoded:
            patched = bytearray(data)
            struct.pack_into("<I", patched, start + 24, size)
            return bytes(patched)
        start += 4
    raise AssertionError(f"목차에 {name} 항목이 없다")


@pytest.mark.parametrize("delta", [-100, 100], ids=["declared-smaller", "declared-larger"])
def test_entry_whose_size_differs_from_the_declared_size_is_an_error_of_that_file(
    delta: int,
) -> None:
    """상한은 목차에 적힌 크기로 판정하므로, 실제로 풀린 양이 그와 다르면 그 파일을 읽지 않는다.

    적힌 크기보다 많이 풀리는 항목을 끝까지 풀면, 작게 적힌 크기로 상한을 통과한 묶음이 메모리를
    바닥낼 수 있다(ADR-045).
    """
    actual = len(jsonl_bytes(normal_bundle().scenes))
    data = patch_declared_size(to_zip_bytes(normal_bundle()), SCENES, actual + delta)

    bundle = read(data)

    assert error_keys(bundle) == [(SCENES, None)]
    assert SCENES not in bundle.jsonl_files
    assert bundle.jsonl_files[SENTENCES] == to_read_bundle(normal_bundle()).jsonl_files[SENTENCES]
    assert set(bundle.vector_files) == {VECTORS}


def test_corrupted_entry_is_an_error_of_that_file_not_an_exception() -> None:
    """zip의 목차는 멀쩡하고 항목의 압축된 데이터가 깨졌다. 그 파일의 오류이며 나머지는 읽는다."""
    data = bytearray(to_zip_bytes(normal_bundle()))
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as archive:
        info = archive.getinfo(SENTENCES)
    # 로컬 헤더는 30바이트에 이름과 추가 필드가 붙는다. 그 뒤가 압축된 데이터다.
    name_length, extra_length = struct.unpack_from("<HH", data, info.header_offset + 26)
    body = info.header_offset + 30 + name_length + extra_length
    for offset in range(body, body + info.compress_size):
        data[offset] ^= 0xFF

    bundle = read(bytes(data))

    assert error_keys(bundle) == [(SENTENCES, None)]
    assert SENTENCES not in bundle.jsonl_files
    assert set(bundle.jsonl_files) == {SCENES}
    assert set(bundle.vector_files) == {VECTORS}


# --- 푼 양을 미리 막을 수 없는 압축 방식 (1차 리뷰 SEC-1) ------------------------------

# zipfile은 DEFLATED에서만 풀 양을 정해 두고 푼다. 나머지 방식은 읽은 압축 덩어리를 끝까지 푼 뒤에
# 자르므로, 목차에 적힌 크기로는 메모리를 막을 수 없다.
UNBOUNDED_METHODS = [
    pytest.param(zipfile.ZIP_BZIP2, id="bzip2"),
    pytest.param(zipfile.ZIP_LZMA, id="lzma"),
    pytest.param(zipfile.ZIP_ZSTANDARD, id="zstandard"),
]


def recompressed(data: bytes, name: str, compress_type: int) -> bytes:
    """data의 zip에서 name 항목만 compress_type으로 다시 담은 zip. 나머지 항목은 deflate다."""
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            method = compress_type if info.filename == name else zipfile.ZIP_DEFLATED
            target.writestr(info.filename, source.read(info), compress_type=method)
    return buffer.getvalue()


@pytest.fixture
def opened_entries(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """ZipFile.open으로 연 항목의 이름. zip을 만든 뒤 읽기 직전에 목록을 비운다."""
    names: list[str] = []
    original_open = zipfile.ZipFile.open

    def recording_open(self: zipfile.ZipFile, name: Any, *args: Any, **kwargs: Any) -> Any:
        names.append(name.filename if isinstance(name, zipfile.ZipInfo) else str(name))
        return original_open(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", recording_open)
    return names


@pytest.mark.parametrize("compress_type", UNBOUNDED_METHODS)
def test_entry_compressed_with_a_method_that_cannot_be_bounded_is_not_opened(
    compress_type: int, opened_entries: list[str]
) -> None:
    """TC-3.2.12: bzip2, LZMA, Zstandard로 담긴 항목은 열지 않고 그 파일의 오류로 둔다.

    나머지 파일은 읽는다(1차 리뷰 SEC-1).
    """
    data = recompressed(to_zip_bytes(normal_bundle()), SCENES, compress_type)
    opened_entries.clear()

    bundle = read(data)

    assert error_keys(bundle) == [(SCENES, None)]
    assert "압축 방식" in bundle.errors[0].reason
    assert SCENES not in opened_entries
    assert SCENES not in bundle.jsonl_files
    expected = to_read_bundle(normal_bundle())
    assert bundle.jsonl_files[SENTENCES] == expected.jsonl_files[SENTENCES]
    assert bundle.vector_files == expected.vector_files


def test_bzip2_entry_declaring_a_small_size_is_never_decompressed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """리뷰의 재현: 목차에는 100바이트로 적고 실제로는 0으로 8MiB인 bzip2 항목.

    목차의 크기로 상한을 통과해도, 압축을 풀기 시작하면 zipfile이 덩어리를 끝까지 푼다. 그래서 푸는
    것 자체를 시작하지 않아야 한다(ADR-045, E3 "못 박을 것").
    """
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = "bomb.jsonl"
    deflated = to_zip_bytes(draft, overrides={"bomb.jsonl": b"\0" * (8 * ONE_MB)})
    data = patch_declared_size(
        recompressed(deflated, "bomb.jsonl", zipfile.ZIP_BZIP2), "bomb.jsonl", 100
    )
    decompressors: list[object] = []
    original = bz2.BZ2Decompressor

    def recording_decompressor() -> bz2.BZ2Decompressor:
        decompressor = original()
        decompressors.append(decompressor)
        return decompressor

    monkeypatch.setattr(bz2, "BZ2Decompressor", recording_decompressor)

    bundle = read(data)

    assert error_keys(bundle) == [("bomb.jsonl", None)]
    assert decompressors == []


@pytest.mark.parametrize(
    "compress_type",
    [
        pytest.param(zipfile.ZIP_STORED, id="stored"),
        pytest.param(zipfile.ZIP_DEFLATED, id="deflated"),
    ],
)
def test_stored_and_deflated_entries_are_read(compress_type: int) -> None:
    """푼 양을 정해 두고 읽을 수 있는 두 방식은 그대로 읽는다."""
    draft = normal_bundle()
    data = recompressed(to_zip_bytes(draft), SCENES, compress_type)

    bundle = read(data)

    assert bundle == to_read_bundle(draft)


# --- TC-3.2.4 manifest.json -------------------------------------------------------


def with_manifest(content: bytes | None) -> bytes:
    """정상 묶음에서 manifest.json만 content로 바꾼다. None이면 뺀다."""
    return to_zip_bytes(normal_bundle(), overrides={MANIFEST: content})


def manifest_in_folder() -> bytes:
    draft = normal_bundle()
    manifest = json.dumps(draft.manifest).encode()
    return to_zip_bytes(draft, overrides={MANIFEST: None}, extra={"bundle/manifest.json": manifest})


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(with_manifest(None), id="missing"),
        pytest.param(with_manifest(b"{not json"), id="not-json"),
        pytest.param(manifest_in_folder(), id="inside-a-folder"),
        pytest.param(with_manifest(b"\xff\xfe{}"), id="not-utf8"),
        pytest.param(with_manifest(b""), id="empty"),
    ],
)
def test_manifest_that_cannot_be_read_gives_one_manifest_error(data: bytes) -> None:
    """TC-3.2.4: file이 manifest.json이고 line_no가 없는 오류 하나. 다른 파일은 읽을 수 없다."""
    bundle = read(data)

    assert error_keys(bundle) == [(MANIFEST, None)]
    assert_unread_bundle(bundle)


def test_manifest_with_json_null_is_read_and_told_apart_from_a_missing_one() -> None:
    """manifest.json에 적힌 JSON의 null은 읽은 것이다. 읽지 못한 경우와 manifest_read로 가른다."""
    bundle = read(with_manifest(b"null"))

    assert bundle.errors == []
    assert bundle.manifest_read is True
    assert bundle.manifest is None
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


# --- TC-3.2.5 manifest에 적힌 파일이 묶음에 없음 -------------------------------------


def test_missing_scenes_file_does_not_stop_reading_the_other_files() -> None:
    """TC-3.2.5: file이 scenes.jsonl인 오류 하나이고, 문장 파일과 벡터 파일은 읽은 값이 있다."""
    draft = normal_bundle()
    expected = to_read_bundle(draft)

    bundle = read(to_zip_bytes(draft, overrides={SCENES: None}))

    assert error_keys(bundle) == [(SCENES, None)]
    assert bundle.manifest == draft.manifest
    # 읽지 못한 파일은 빈 목록이 아니라 키가 없다(app/core/ports.py의 ReadBundle).
    assert SCENES not in bundle.jsonl_files
    assert bundle.jsonl_files == {SENTENCES: expected.jsonl_files[SENTENCES]}
    assert bundle.vector_files == expected.vector_files


def test_every_missing_file_is_an_error_of_its_own() -> None:
    bundle = read(
        to_zip_bytes(normal_bundle(), overrides={SENTENCES: None, SCENES: None, VECTORS: None})
    )

    assert error_keys(bundle) == [(SENTENCES, None), (SCENES, None), (VECTORS, None)]
    assert bundle.manifest_read is True
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


def test_file_inside_a_folder_is_not_the_file_named_at_the_top() -> None:
    """파일은 zip의 최상위에 둔다(AI_CONTRACT.md 2절). 폴더 안의 같은 이름은 그 파일이 아니다."""
    draft = normal_bundle()
    data = to_zip_bytes(
        draft, overrides={SCENES: None}, extra={"bundle/scenes.jsonl": jsonl_bytes(draft.scenes)}
    )

    bundle = read(data)

    assert error_keys(bundle) == [(SCENES, None)]
    assert SCENES not in bundle.jsonl_files


# --- TC-3.2.13 manifest.json에 적은 폴더 이름 ------------------------------------------


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        pytest.param("scenes", "data/scenes.jsonl", id="folder"),
        pytest.param("scenes", "./scenes.jsonl", id="dot"),
        pytest.param("scenes", "/scenes.jsonl", id="root"),
        pytest.param("embeddings", "data/x.parquet", id="vector-file-in-folder"),
    ],
)
def test_file_name_with_a_folder_in_manifest_is_not_read(
    kind: str, name: str, opened_entries: list[str]
) -> None:
    """TC-3.2.13: manifest.json에 `/`가 든 이름을 적으면, zip에 그 이름의 항목이 있어도 열지 않는다.

    파일은 zip의 최상위에 두고 manifest.json에는 파일 이름만 적는다(AI_CONTRACT.md 2절, ADR-050).
    나머지 파일은 읽는다. JSONL 파일과 벡터 파일에 똑같이 건다(4차 리뷰 TST-3).
    """
    draft = normal_bundle()
    expected = to_read_bundle(normal_bundle())
    if kind == "scenes":
        draft.manifest["files"]["scenes"] = name
        expected_jsonl = {SENTENCES: expected.jsonl_files[SENTENCES]}
        expected_vectors = expected.vector_files
    else:
        draft.manifest["files"]["embeddings"]["muq-mulan"] = name
        draft.vectors = {name: draft.vectors[VECTORS]}
        expected_jsonl = expected.jsonl_files
        expected_vectors = {}
    data = to_zip_bytes(draft)
    assert name in zipfile.ZipFile(io.BytesIO(data)).namelist()
    opened_entries.clear()

    bundle = read(data)

    assert error_keys(bundle) == [(name, None)]
    assert "최상위" in bundle.errors[0].reason
    assert name not in opened_entries
    assert bundle.jsonl_files == expected_jsonl
    assert bundle.vector_files == expected_vectors


# --- TC-3.2.6 JSONL의 줄 ---------------------------------------------------------

BAD_LINE_MARKER = "깨진-줄의-본문-표시"


@pytest.mark.parametrize("blank", ["", "   \t"], ids=["empty-line", "whitespace-only-line"])
def test_jsonl_counts_lines_from_one_including_blank_lines_and_keeps_reading_past_a_bad_line(
    blank: str,
) -> None:
    """TC-3.2.6: 3번째 줄이 JSON이 아니고 5번째 줄 자리에 빈 줄이 끼었다.

    오류는 line_no 3 하나이고, 빈 줄은 오류가 아니며, 빈 줄 뒤의 줄은 빈 줄을 센 번호로 읽힌다.
    """
    draft = normal_bundle()
    lines = [json.dumps(value, ensure_ascii=False) for value in draft.sentences]
    lines[2] = "{" + BAD_LINE_MARKER
    lines.insert(4, blank)
    content = ("\n".join(lines) + "\n").encode()

    bundle = read(to_zip_bytes(draft, overrides={SENTENCES: content}))

    assert error_keys(bundle) == [(SENTENCES, 3)]
    assert BAD_LINE_MARKER not in bundle.errors[0].reason
    sentences = bundle.jsonl_files[SENTENCES]
    # 줄 1, 2는 idx 0, 1이고 줄 3은 깨졌다. 줄 4는 idx 3, 줄 5는 빈 줄, 줄 6부터 11은 idx 4부터 9다.
    assert [line.line_no for line in sentences] == [1, 2, 4, 6, 7, 8, 9, 10, 11]
    assert [line.value for line in sentences] == [
        draft.sentences[idx] for idx in (0, 1, 3, 4, 5, 6, 7, 8, 9)
    ]
    # 다른 파일은 그대로 읽는다.
    assert bundle.jsonl_files[SCENES] == to_read_bundle(draft).jsonl_files[SCENES]


def test_every_bad_line_is_an_error_of_its_own() -> None:
    content = b'{"a": 1}\n{oops\n[1, 2]\nnot json\n"text"\n'

    bundle = read(to_zip_bytes(normal_bundle(), overrides={SENTENCES: content}))

    assert error_keys(bundle) == [(SENTENCES, 2), (SENTENCES, 4)]
    assert bundle.jsonl_files[SENTENCES] == [
        JsonLine(line_no=1, value={"a": 1}),
        JsonLine(line_no=3, value=[1, 2]),
        JsonLine(line_no=5, value="text"),
    ]


def test_jsonl_with_crlf_line_endings_has_the_same_line_numbers() -> None:
    draft = normal_bundle()
    content = "".join(json.dumps(value) + "\r\n" for value in draft.sentences).encode()

    bundle = read(to_zip_bytes(draft, overrides={SENTENCES: content}))

    assert bundle.errors == []
    assert bundle.jsonl_files[SENTENCES] == to_read_bundle(draft).jsonl_files[SENTENCES]


def test_unicode_line_separator_inside_a_json_string_does_not_split_the_line() -> None:
    """JSON 문자열 안에는 U+2028 같은 글자가 그대로 올 수 있다. 줄은 `\\n`에서만 나뉜다."""
    value = {"idx": 0, "is_paragraph_start": True, "text": "앞 뒤\u0085끝"}
    content = (json.dumps(value, ensure_ascii=False) + "\n").encode()

    bundle = read(to_zip_bytes(normal_bundle(), overrides={SENTENCES: content}))

    assert bundle.errors == []
    assert bundle.jsonl_files[SENTENCES] == [JsonLine(line_no=1, value=value)]


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_line_with_a_non_standard_json_constant_is_not_json(constant: str) -> None:
    """NaN과 Infinity는 JSON(RFC 8259)이 아니다. Python의 json이 받아 주어도 JSON이 아닌 줄이다."""
    content = f'{{"idx": 0}}\n{{"valence": {constant}}}\n'.encode()

    bundle = read(to_zip_bytes(normal_bundle(), overrides={SENTENCES: content}))

    assert error_keys(bundle) == [(SENTENCES, 2)]
    assert bundle.jsonl_files[SENTENCES] == [JsonLine(line_no=1, value={"idx": 0})]


def test_deeply_nested_line_is_an_error_not_an_exception() -> None:
    """너무 깊게 중첩된 JSON에는 json이 ValueError가 아닌 RecursionError를 낸다. 그 줄의 오류다.

    Python 3.14의 json은 10만 겹은 읽고 100만 겹에서 RecursionError를 낸다.
    """
    depth = 1_000_000
    content = b'{"idx": 0}\n' + b"[" * depth + b"]" * depth + b"\n"

    bundle = read(to_zip_bytes(normal_bundle(), overrides={SENTENCES: content}))

    assert error_keys(bundle) == [(SENTENCES, 2)]
    assert bundle.jsonl_files[SENTENCES] == [JsonLine(line_no=1, value={"idx": 0})]


def test_jsonl_that_is_not_utf8_is_an_error_of_that_file() -> None:
    """TC-3.2.6: UTF-8로 읽을 수 없는 바이트가 든 scenes.jsonl은 그 파일의 오류(line_no 없음)다."""
    draft = normal_bundle()
    content = jsonl_bytes(draft.scenes[:1]) + b'{"id": "s2", "caption": "\xff\xfe"}\n'

    bundle = read(to_zip_bytes(draft, overrides={SCENES: content}))

    assert error_keys(bundle) == [(SCENES, None)]
    assert SCENES not in bundle.jsonl_files
    assert bundle.jsonl_files[SENTENCES] == to_read_bundle(draft).jsonl_files[SENTENCES]
    assert set(bundle.vector_files) == {VECTORS}


# --- TC-3.2.7 벡터 파일 ----------------------------------------------------------


@pytest.mark.parametrize(
    ("float_type", "arrow_type"),
    [("float32", pa.float32()), ("float64", pa.float64())],
)
def test_embedding_column_of_32_or_64_bit_floats_is_read_as_python_floats(
    float_type: Any, arrow_type: pa.DataType
) -> None:
    """TC-3.2.7: 두 경우 모두 오류가 없고 값이 넣은 것과 같다."""
    draft = normal_bundle()
    data = to_zip_bytes(draft, float_type=float_type)
    # 전제: 벡터 파일의 embedding 열이 실제로 그 타입이다.
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        schema = pq.read_schema(pa.BufferReader(archive.read(VECTORS)))
    assert schema.field("embedding").type == pa.list_(arrow_type)

    bundle = read(data)

    assert bundle.errors == []
    assert bundle.vector_files == to_read_bundle(draft).vector_files
    for row in bundle.vector_files[VECTORS]:
        assert row.embedding is not None
        assert all(type(value) is float for value in row.embedding)


def test_64_bit_values_are_returned_without_rounding_to_32_bits() -> None:
    """64비트 실수의 값을 32비트로 줄이지 않는다. 32비트로 저장하는 것은 저장하는 쪽의 일이다."""
    ids, _ = normal_vector_columns()
    values = [[0.1, 1 / 3, 2**-40], [0.2, 0.3, 0.7], [1.0, 0.0, 1e-300]]
    vector_file = parquet_bytes(
        {
            "id": pa.array(ids, pa.string()),
            "embedding": pa.array(values, pa.list_(pa.float64())),
        }
    )

    bundle = read(to_zip_bytes(normal_bundle(), overrides={VECTORS: vector_file}))

    assert bundle.errors == []
    assert [row.embedding for row in bundle.vector_files[VECTORS]] == values


def test_other_columns_of_a_vector_file_are_ignored() -> None:
    ids, values = normal_vector_columns()
    vector_file = parquet_bytes(
        {
            "note": pa.array(["a", "b", "c"]),
            "embedding": pa.array(values, pa.list_(pa.float32())),
            "id": pa.array(ids, pa.string()),
        }
    )

    bundle = read(to_zip_bytes(normal_bundle(), overrides={VECTORS: vector_file}))

    assert bundle.errors == []
    assert bundle.vector_files == to_read_bundle(normal_bundle()).vector_files


def test_values_of_a_vector_file_are_passed_through_unchecked() -> None:
    """id가 문자열이 아니거나 값에 null이 섞여도 읽은 그대로 담는다. 검사는 검증 로직의 일이다."""
    vector_file = parquet_bytes(
        {
            "id": pa.array([1, None], pa.int64()),
            "embedding": pa.array([[0.5, None], []], pa.list_(pa.float64())),
        }
    )

    bundle = read(to_zip_bytes(normal_bundle(), overrides={VECTORS: vector_file}))

    assert bundle.errors == []
    assert bundle.vector_files[VECTORS] == [
        VectorRow(id=1, embedding=[0.5, None]),
        VectorRow(id=None, embedding=[]),
    ]


def test_row_whose_embedding_is_null_is_passed_through_as_none() -> None:
    """embedding이 null인 행이 있어도 파일 전체를 읽지 못한 것으로 치지 않는다(1차 리뷰 COR-3).

    그 행은 embedding이 None인 행으로 넘긴다. 그 벡터를 장면의 ID와 함께 오류로 올리고, 같은 파일의
    다른 오류도 함께 찾는 것은 검증 로직의 일이다(E3 S3.2 "어댑터는 규격을 검사하지 않습니다").
    """
    ids, values = normal_vector_columns()
    vector_file = parquet_bytes(
        {
            "id": pa.array(ids, pa.string()),
            "embedding": pa.array([values[0], None, values[2]], pa.list_(pa.float32())),
        }
    )

    bundle = read(to_zip_bytes(normal_bundle(), overrides={VECTORS: vector_file}))

    assert bundle.errors == []
    assert bundle.vector_files[VECTORS] == [
        VectorRow(id="s1", embedding=values[0]),
        VectorRow(id="s2", embedding=None),
        VectorRow(id="s3", embedding=values[2]),
    ]


def vector_file_without(column: str) -> bytes:
    ids, values = normal_vector_columns()
    columns = {
        "id": pa.array(ids, pa.string()),
        "embedding": pa.array(values, pa.list_(pa.float32())),
    }
    del columns[column]
    return parquet_bytes(columns)


def vector_file_with_embedding_as_text() -> bytes:
    ids, _ = normal_vector_columns()
    return parquet_bytes(
        {"id": pa.array(ids, pa.string()), "embedding": pa.array(["0.1", "0.2", "0.3"])}
    )


@pytest.mark.parametrize(
    "vector_file",
    [
        pytest.param(b"not a parquet file", id="not-parquet"),
        pytest.param(b"", id="empty"),
        pytest.param(vector_file_without("embedding"), id="no-embedding-column"),
        pytest.param(vector_file_without("id"), id="no-id-column"),
        pytest.param(vector_file_with_embedding_as_text(), id="embedding-is-not-a-list"),
    ],
)
def test_vector_file_that_cannot_be_read_gives_one_error_of_that_file(vector_file: bytes) -> None:
    """TC-3.2.7: file이 그 벡터 파일이고 line_no가 없는 오류 하나. 다른 파일은 읽는다."""
    draft = normal_bundle()

    bundle = read(to_zip_bytes(draft, overrides={VECTORS: vector_file}))

    assert error_keys(bundle) == [(VECTORS, None)]
    assert VECTORS not in bundle.vector_files
    assert bundle.jsonl_files == to_read_bundle(draft).jsonl_files


def test_truncated_parquet_is_an_error_of_that_file() -> None:
    vector_file = to_zip_bytes(normal_bundle())
    with zipfile.ZipFile(io.BytesIO(vector_file)) as archive:
        parquet = archive.read(VECTORS)

    bundle = read(to_zip_bytes(normal_bundle(), overrides={VECTORS: parquet[: len(parquet) // 2]}))

    assert error_keys(bundle) == [(VECTORS, None)]
    assert VECTORS not in bundle.vector_files


# --- TC-3.2.8 디스크에 풀지 않음 ---------------------------------------------------


def snapshot(root: Path) -> set[Path]:
    return set(root.rglob("*"))


# 파일이나 폴더를 만드는 함수. 묶음을 읽는 동안 이 가운데 하나라도 부르면, 만든 것을 끝나기 전에
# 지우더라도 디스크에 푼 것이다(1차 리뷰 TST-1). 끝난 뒤의 스냅숏만 보면 그런 구현이 초록이 된다.
# open을 거치지 않고 파일을 여는 io와 pyarrow의 함수, 그리고 만든 것을 지우는 함수도 막는다. 묶음을
# 읽는 동안 지울 것이 있다면 무엇으로든 만든 것이다(2차 리뷰 TST-2).
FILE_CREATING_FUNCTIONS: list[tuple[Any, str]] = [
    (builtins, "open"),
    (io, "open"),
    (io, "FileIO"),
    (os, "open"),
    (os, "mkdir"),
    (os, "makedirs"),
    (os, "remove"),
    (os, "unlink"),
    (os, "rmdir"),
    (shutil, "rmtree"),
    (tempfile, "mkstemp"),
    (tempfile, "mkdtemp"),
    (tempfile, "NamedTemporaryFile"),
    (tempfile, "TemporaryFile"),
    (tempfile, "SpooledTemporaryFile"),
    (tempfile, "TemporaryDirectory"),
    (pa, "OSFile"),
    (pa, "output_stream"),
    (pa, "memory_map"),
    (pafs, "LocalFileSystem"),
]


@contextmanager
def files_cannot_be_created(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """블록 안에서 파일이나 폴더를 만드는 함수를 부르면 실패하게 하고, 부른 함수의 이름을 남긴다.

    어댑터는 예외를 받아 그 파일의 오류로 바꾸므로, 부른 이름을 따로 남겨 확인한다.
    """
    calls: list[str] = []

    def refusing(name: str) -> Callable[..., None]:
        def refuse(*args: Any, **kwargs: Any) -> None:
            calls.append(name)
            raise AssertionError(f"묶음을 읽다가 {name}을 불렀다")

        return refuse

    with monkeypatch.context() as patch:
        for module, name in FILE_CREATING_FUNCTIONS:
            patch.setattr(module, name, refusing(f"{module.__name__}.{name}"))
        yield calls


def test_bundle_is_read_in_memory_and_names_are_never_used_as_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.2.8: `../evil.txt`와 `/tmp/evil.txt` 같은 이름이 든 묶음을 디스크에 풀지 않고 읽는다.

    작업 폴더는 빈 임시 폴더이고, extract와 extractall은 부르면 실패한다. 임시 파일이 생기면
    보이도록 tempfile의 폴더도 이 테스트의 폴더로 옮긴다.
    """
    parent = tmp_path / "parent"
    workdir = parent / "work"
    tempdir = tmp_path / "tempfiles"
    workdir.mkdir(parents=True)
    tempdir.mkdir()
    monkeypatch.chdir(workdir)
    monkeypatch.setattr(tempfile, "tempdir", str(tempdir))

    extract_calls: list[str] = []

    def fail(name: str) -> Callable[..., None]:
        def refuse(*args: Any, **kwargs: Any) -> None:
            extract_calls.append(name)
            raise AssertionError(f"ZipFile.{name}을 불렀다")

        return refuse

    monkeypatch.setattr(zipfile.ZipFile, "extract", fail("extract"))
    monkeypatch.setattr(zipfile.ZipFile, "extractall", fail("extractall"))

    draft = normal_bundle()
    # 이름을 그대로 경로로 쓰면 작업 폴더의 부모나 이 테스트의 폴더에 파일이 생긴다.
    absolute_inside_tmp = (tmp_path / "absolute-evil.txt").as_posix()
    evil_names = ["../evil.txt", "/tmp/evil.txt", absolute_inside_tmp]
    data = to_zip_bytes(draft, extra={name: b"evil" for name in evil_names})
    before = snapshot(tmp_path)

    with files_cannot_be_created(monkeypatch) as file_calls:
        bundle = read(data)

    assert file_calls == []
    assert bundle.errors == []
    assert bundle == to_read_bundle(draft)
    assert extract_calls == []
    assert snapshot(tmp_path) == before
    assert list(workdir.iterdir()) == []


def test_manifest_naming_a_path_outside_never_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """manifest.json이 `../`가 든 이름을 가리키면 그 파일을 읽지 않는다.

    작업 폴더의 부모에 같은 이름의 파일이 있어도, zip에 같은 이름의 항목이 있어도 읽지 않는다.
    `/`가 든 이름은 그 파일의 오류이며(AI_CONTRACT.md 2절, ADR-050), 이름을 디스크의 경로로 쓰지도
    않는다.
    """
    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.chdir(workdir)
    (tmp_path / "outside.jsonl").write_text('{"from": "disk"}\n', encoding="utf-8")
    draft = normal_bundle()
    draft.manifest["files"]["sentences"] = "../outside.jsonl"
    draft.manifest["files"]["scenes"] = "../missing.jsonl"
    data = to_zip_bytes(
        draft, overrides={"../outside.jsonl": b'{"from": "zip"}\n', "../missing.jsonl": None}
    )

    with files_cannot_be_created(monkeypatch) as file_calls:
        bundle = read(data)

    assert file_calls == []
    assert "../outside.jsonl" not in bundle.jsonl_files
    assert error_keys(bundle) == [("../outside.jsonl", None), ("../missing.jsonl", None)]


# --- TC-3.2.9 manifest의 모양이 기대와 다름 ------------------------------------------


def test_files_that_is_a_list_is_returned_as_read_without_errors() -> None:
    """TC-3.2.9: files가 목록이면 읽을 파일을 꺼낼 수 없다. 오류는 검증이 낸다(TC-3.3.2)."""
    draft = normal_bundle()
    draft.manifest["files"] = [SENTENCES, SCENES, VECTORS]

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest_read is True
    assert bundle.manifest == draft.manifest
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


def test_file_name_that_is_not_a_string_is_skipped_and_the_others_are_read() -> None:
    """TC-3.2.9: files.sentences가 숫자다. 꺼낼 수 있는 이름(scenes, 벡터 파일)은 읽는다."""
    draft = normal_bundle()
    draft.manifest["files"]["sentences"] = 7
    expected = to_read_bundle(draft)

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest == draft.manifest
    assert bundle.jsonl_files == {SCENES: expected.jsonl_files[SCENES]}
    assert bundle.vector_files == expected.vector_files


def test_manifest_that_is_a_list_is_returned_as_read_without_errors() -> None:
    """TC-3.2.9: manifest.json이 목록이다. 읽은 값이 그대로 나오고 읽을 파일은 없다."""
    draft = normal_bundle()
    draft.manifest = [draft.manifest]

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest_read is True
    assert bundle.manifest == draft.manifest
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


@pytest.mark.parametrize(
    "embeddings",
    [
        pytest.param([VECTORS], id="embeddings-is-a-list"),
        pytest.param(VECTORS, id="embeddings-is-a-string"),
        pytest.param({"muq-mulan": 3}, id="name-is-a-number"),
        pytest.param({"muq-mulan": None}, id="name-is-null"),
    ],
)
def test_embeddings_of_an_unexpected_shape_are_skipped_without_errors(embeddings: object) -> None:
    draft = normal_bundle()
    draft.manifest["files"]["embeddings"] = embeddings

    bundle = read(to_zip_bytes(draft))

    assert bundle.errors == []
    assert set(bundle.jsonl_files) == {SENTENCES, SCENES}
    assert bundle.vector_files == {}


def test_file_named_twice_is_read_once_and_reported_once() -> None:
    """같은 이름이 두 번 적혀도 한 번 읽고, 없으면 오류도 한 번이다."""
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = SENTENCES
    draft.manifest["files"]["embeddings"] = {
        "muq-mulan": "gone.parquet",
        "test-random": "gone.parquet",
    }

    bundle = read(to_zip_bytes(draft))

    assert error_keys(bundle) == [("gone.parquet", None)]
    assert list(bundle.jsonl_files) == [SENTENCES]


def test_name_missing_as_both_a_jsonl_and_a_vector_file_is_reported_once() -> None:
    """files.scenes와 한 모델의 벡터 파일이 같은 없는 이름을 가리키면 오류는 하나다(2차 리뷰 TST-5).

    JSONL 파일과 벡터 파일은 따로 읽으므로, 같은 오류를 하나로 줄이지 않으면 같은 오류가 두 번
    나온다. 고칠 곳 하나가 오류 하나로 보여야 한다(E3 S3.3).
    """
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = "gone.bin"
    draft.manifest["files"]["embeddings"] = {"muq-mulan": "gone.bin"}

    bundle = read(to_zip_bytes(draft, overrides={"gone.bin": None}))

    assert error_keys(bundle) == [("gone.bin", None)]
    assert list(bundle.jsonl_files) == [SENTENCES]
    assert bundle.vector_files == {}


class CountingName(str):
    """다룰 때마다 수를 세는 파일 이름. 이름을 겹치지 않게 모으는 데 몇 번 다루는지 본다.

    comparisons는 `==`만 센다. uses는 `==`에 더해 해시, `in`, 글자 꺼내기, str(), 모든 속성 접근을
    센다(3차 리뷰 TST-1). 조회마다 집합을 새로 만들면 `==` 없이 해시만 n²번 부르기 때문이다.
    """

    comparisons = 0
    uses = 0

    def __eq__(self, other: object) -> bool:
        CountingName.comparisons += 1
        CountingName.uses += 1
        return str.__eq__(self, other)

    def __hash__(self) -> int:
        CountingName.uses += 1
        return str.__hash__(self)

    def __contains__(self, key: object) -> bool:
        CountingName.uses += 1
        return str.__contains__(self, cast(str, key))

    def __getitem__(self, key: Any) -> str:
        CountingName.uses += 1
        return str.__getitem__(self, key)

    def __str__(self) -> str:
        CountingName.uses += 1
        return str.__str__(self)

    def __getattribute__(self, name: str) -> Any:
        CountingName.uses += 1
        return super().__getattribute__(name)


def unique_names_uses(count: int) -> int:
    """이름 count개(와 겹친 이름 하나, 문자열이 아닌 값 둘)를 모으며 이름을 다룬 횟수."""
    names = [CountingName(f"vectors-{n}.parquet") for n in range(count)]
    CountingName.uses = 0
    assert _unique_names([*names, names[0], 7, None]) == names
    return CountingName.uses


def test_collecting_named_files_does_not_compare_every_pair_of_names() -> None:
    """manifest.json에 적힌 이름이 늘어도 견주는 횟수가 이름 수의 제곱으로 늘지 않는다.

    1차 리뷰 SEC-4.

    이름을 목록에 모으며 `in`으로 겹침을 보면, 이름 n개에 n²/2번을 견준다. manifest.json 하나로
    요청 스레드를 오래 붙잡을 수 있다. `in set(found)`처럼 조회마다 집합을 새로 만들어도 n²/2번
    해시한다(3차 리뷰 TST-1). 그래서 다룬 횟수를 이름 수가 4배인 경우와 견준다. 비례하면 4배이고
    제곱이면 16배다.
    """
    names = [CountingName(f"vectors-{n}.parquet") for n in range(2000)]
    CountingName.comparisons = 0

    unique = _unique_names([*names, names[0], 7, None])

    assert unique == names
    assert CountingName.comparisons < len(names)
    small, large = unique_names_uses(500), unique_names_uses(2000)
    assert large < 3 * 2000
    assert large < 6 * small


class CountingEntryName(str):
    """zip 항목의 이름. 견주거나(`==`, `in`) 해시하거나 글자를 꺼내거나 속성에 닿을 때마다 센다.

    없는 파일의 reason을 만들며 항목의 이름을 몇 번 다루는지 본다. 어떤 방식으로 견주든(rsplit,
    endswith, in, ==) 세어지도록 메서드 호출을 모두 센다. `__class__`처럼 `__`로 시작하는 속성도
    센다. pathlib은 이름을 C에서 나누므로, PurePosixPath(이름)이 이름에 닿는 것은 `__class__`를
    읽는 것 하나뿐이다(3차 리뷰 TST-1). 해시도 센다. 조회마다 집합을 새로 만드는 구현은 `==` 없이
    해시만 부른다.
    """

    uses = 0

    def __eq__(self, other: object) -> bool:
        CountingEntryName.uses += 1
        return str.__eq__(self, other)

    def __hash__(self) -> int:
        CountingEntryName.uses += 1
        return str.__hash__(self)

    def __contains__(self, key: object) -> bool:
        CountingEntryName.uses += 1
        return str.__contains__(self, cast(str, key))

    def __getitem__(self, key: Any) -> str:
        CountingEntryName.uses += 1
        return str.__getitem__(self, key)

    def __str__(self) -> str:
        CountingEntryName.uses += 1
        return str.__str__(self)

    def __getattribute__(self, name: str) -> Any:
        CountingEntryName.uses += 1
        return super().__getattribute__(name)


def missing_files_uses(count: int, monkeypatch: pytest.MonkeyPatch) -> int:
    """폴더 안의 항목 count개와 manifest.json에 적힌 없는 파일 count개를 읽으며 항목의 이름을 다룬
    횟수. 없는 파일마다 오류가 하나씩인지도 확인한다."""
    draft = normal_bundle()
    draft.manifest["files"]["embeddings"] = {
        f"model-{n}": f"missing-{n}.parquet" for n in range(count)
    }
    data = to_zip_bytes(draft, extra={f"folder/entry-{n}.bin": b"" for n in range(count)})
    original_infolist = zipfile.ZipFile.infolist

    def counting_infolist(self: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
        infos = original_infolist(self)
        for info in infos:
            info.filename = CountingEntryName(info.filename)
        return infos

    with monkeypatch.context() as patch:
        patch.setattr(zipfile.ZipFile, "infolist", counting_infolist)
        CountingEntryName.uses = 0
        bundle = read(data)

    assert error_keys(bundle) == [(f"missing-{n}.parquet", None) for n in range(count)]
    return CountingEntryName.uses


def test_missing_files_are_reported_without_scanning_every_entry_for_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """폴더 안의 항목 n개와 manifest.json에 적힌 없는 파일 n개를 읽어도, 항목의 이름을 다루는
    횟수가 n의 제곱으로 늘지 않는다(2차 리뷰 TST-3, 1차 리뷰 SEC-4).

    없는 파일마다 모든 항목을 훑어 폴더 안에 같은 이름이 있는지 찾으면 n²번 다룬다. 그러면 30MB의
    묶음 하나로 요청 스레드를 수십 초 붙잡을 수 있다. 없는 파일마다 모든 항목을 pathlib으로 견주어도
    같다(3차 리뷰 TST-1). 그래서 다룬 횟수를 항목과 없는 파일이 4배인 경우와도 견준다. 비례하면
    4배이고 제곱이면 16배다.
    """
    count = 500

    uses = missing_files_uses(count, monkeypatch)

    # 전제: 세는 이름이 실제로 쓰였다. 없는 파일마다 오류가 하나씩인 것은 missing_files_uses가 본다.
    assert uses > 0
    assert uses < 10 * count
    small, large = (
        missing_files_uses(count // 2, monkeypatch),
        missing_files_uses(2 * count, monkeypatch),
    )
    assert large < 10 * 2 * count
    assert large < 6 * small


class ScanCountingEntries(Mapping[str, zipfile.ZipInfo]):
    """zip 항목의 표(_Entries.by_name). 처음부터 끝까지 훑을 때마다 센다.

    keys(), values(), items(), list(), `for`처럼 항목을 훑는 것은 모두 __iter__를 거친다. `in`과
    get은 이름으로 찾으므로 세지 않는다. 그래서 fnmatch나 re처럼 이름을 C에서 견주어
    CountingEntryName에 흔적을 남기지 않는 구현도, 항목을 훑으면 세어진다(4차 리뷰 TST-1).
    """

    scans = 0
    created = 0

    def __init__(self, entries: Mapping[str, zipfile.ZipInfo]) -> None:
        self._entries = dict(entries)
        ScanCountingEntries.created += 1

    def __getitem__(self, key: str) -> zipfile.ZipInfo:
        return self._entries[key]

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[str]:
        ScanCountingEntries.scans += 1
        return iter(self._entries)


def missing_files_scans(count: int, monkeypatch: pytest.MonkeyPatch) -> int:
    """폴더 안의 항목 count개와 manifest.json에 적힌 없는 파일 count개를 읽으며 항목의 표를 훑은
    횟수. 없는 파일마다 오류가 하나씩인지도 확인한다."""
    draft = normal_bundle()
    draft.manifest["files"]["embeddings"] = {
        f"model-{n}": f"missing-{n}.parquet" for n in range(count)
    }
    data = to_zip_bytes(draft, extra={f"folder/entry-{n}.bin": b"" for n in range(count)})
    original_entries = bundle_module._Entries

    def counting_entries(
        *, by_name: Mapping[str, zipfile.ZipInfo], names_in_folders: frozenset[str]
    ) -> Any:
        return original_entries(
            by_name=ScanCountingEntries(by_name), names_in_folders=names_in_folders
        )

    with monkeypatch.context() as patch:
        patch.setattr(bundle_module, "_Entries", counting_entries)
        ScanCountingEntries.scans = ScanCountingEntries.created = 0
        bundle = read(data)

    # 전제: 어댑터가 항목의 표를 실제로 이 표로 만들었다.
    assert ScanCountingEntries.created == 1
    assert error_keys(bundle) == [(f"missing-{n}.parquet", None) for n in range(count)]
    return ScanCountingEntries.scans


@pytest.mark.parametrize("count", [500, 2000])
def test_missing_files_do_not_scan_the_entries_once_for_each(
    count: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """없는 파일이 늘어도 항목의 표를 훑는 횟수는 한 번 이하다(4차 리뷰 TST-1, 1차 리뷰 SEC-4).

    없는 파일마다 fnmatch나 re로 모든 항목을 견주면, 이름을 다루는 횟수는 세어지지 않아도 표를 n번
    훑는다. 항목 4,000개에서 몇 초씩 걸린다.
    """
    assert missing_files_scans(count, monkeypatch) <= 1


# --- 생성 -----------------------------------------------------------------------


@pytest.mark.parametrize(("megabytes", "expected"), [(1, 1_048_576), (2, 2_097_152)])
def test_from_settings_turns_megabytes_into_bytes_with_1024_squared(
    app_env: None, monkeypatch: pytest.MonkeyPatch, megabytes: int, expected: int
) -> None:
    """BUNDLE_MAX_UNCOMPRESSED_SIZE_MB의 1MB는 1024×1024바이트다(docs/CONFIGURATION.md 3.6절).

    상한과 같은 크기는 받고 1바이트 넘는 크기는 거부하므로, 1,000,000바이트로 세거나 단위를 바꾸지
    않으면 둘 가운데 하나가 어긋난다.
    """
    monkeypatch.setenv("BUNDLE_MAX_UNCOMPRESSED_SIZE_MB", str(megabytes))
    reader = ZipBundleReader.from_settings(get_settings())

    assert reader.read(bundle_with_total_size(expected)).errors == []
    assert error_keys(reader.read(bundle_with_total_size(expected + 1))) == [("", None)]


# --- TC-5.3.1 음악 묶음 -------------------------------------------------------------
#
# 어댑터는 manifest.json의 files.tracks와 files.segments에 적힌 JSONL 파일도 책 묶음의 파일과 같은
# 규칙으로 읽는다(E5 T5.3.1). 정상 묶음은 tests/support/music_bundles.py의
# normal_music_bundle()이다.

TRACKS = "tracks.jsonl"
SEGMENTS = "segments.jsonl"
SEGMENT_VECTORS = "segment_embeddings.muq-mulan.parquet"


def test_normal_music_bundle_is_read_without_errors_as_put_in() -> None:
    """TC-5.3.1: manifest, 곡 3줄(1~3), 구간 3줄(1~3), 벡터 3행(id와 실수 512개)이 넣은 그대로다."""
    draft = normal_music_bundle()

    bundle = read(music_to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest_read is True
    assert bundle.manifest == draft.manifest
    assert set(bundle.jsonl_files) == {TRACKS, SEGMENTS}
    tracks = bundle.jsonl_files[TRACKS]
    assert [line.line_no for line in tracks] == [1, 2, 3]
    assert [line.value for line in tracks] == draft.tracks
    assert [cast(dict[str, Any], line.value)["id"] for line in tracks] == [
        "track_a",
        "track_b",
        "track_c",
    ]
    segments = bundle.jsonl_files[SEGMENTS]
    assert [line.line_no for line in segments] == [1, 2, 3]
    assert [line.value for line in segments] == draft.segments
    # 평가 라벨도 넣은 그대로다.
    assert segments[1].value == {
        "id": "a2",
        "track_id": "track_a",
        "start_ms": 40000,
        "end_ms": 95000,
        "valence": 0.25,
        "arousal": -0.5,
        "tags": ["calm", "soft"],
        "gems": ["peacefulness"],
    }
    assert set(bundle.vector_files) == {SEGMENT_VECTORS}
    rows = bundle.vector_files[SEGMENT_VECTORS]
    assert [row.id for row in rows] == ["a1", "a2", "b1"]
    for row, (_, values) in zip(rows, draft.vectors[SEGMENT_VECTORS], strict=True):
        assert row.embedding is not None
        assert len(row.embedding) == 512
        assert all(type(value) is float for value in row.embedding)
        assert list(row.embedding) == values
    # 위의 하나하나를 모아, 오류 없이 읽힌 정상 묶음(music_to_read_bundle)과 통째로 같다.
    assert bundle == music_to_read_bundle(draft)


def test_book_bundle_is_read_as_before_by_the_reader_that_reads_music_files() -> None:
    """TC-5.3.1: 음악 묶음을 읽는 어댑터로 책 묶음을 읽은 결과는 TC-3.2.1과 같다."""
    reader = ZipBundleReader(max_uncompressed_bytes=GENEROUS_LIMIT)

    music = reader.read(music_to_zip_bytes(normal_music_bundle()))
    book = reader.read(to_zip_bytes(normal_bundle()))

    assert music.errors == []
    assert book == to_read_bundle(normal_bundle())
    assert set(book.jsonl_files) == {SENTENCES, SCENES}
    assert set(book.vector_files) == {VECTORS}


def test_music_files_are_read_under_the_names_written_in_manifest() -> None:
    draft = normal_music_bundle()
    draft.manifest["files"] = {
        "tracks": "songs.jsonl",
        "segments": "구간.jsonl",
        "embeddings": {"muq-mulan": "vectors.bin"},
    }
    draft.vectors = {"vectors.bin": draft.vectors[SEGMENT_VECTORS]}

    bundle = read(music_to_zip_bytes(draft))

    assert bundle == music_to_read_bundle(draft)
    assert set(bundle.jsonl_files) == {"songs.jsonl", "구간.jsonl"}
    assert set(bundle.vector_files) == {"vectors.bin"}


@pytest.mark.parametrize(
    "bundle_type",
    [
        pytest.param(None, id="no-bundle-type"),
        pytest.param("book", id="book"),
        pytest.param("audio", id="unknown-bundle-type"),
    ],
)
def test_tracks_file_is_read_whatever_the_bundle_type_says(bundle_type: str | None) -> None:
    """어댑터는 묶음의 종류(bundle_type)를 보지 않고 files에 적힌 키의 파일을 읽는다(ADR-048).

    files에는 tracks만 적는다. zip에 든 segments.jsonl과 벡터 파일은 적히지 않았으므로 읽지 않는다.
    """
    draft = normal_music_bundle()
    if bundle_type is None:
        del draft.manifest["bundle_type"]
    else:
        draft.manifest["bundle_type"] = bundle_type
    draft.manifest["files"] = {"tracks": TRACKS}

    bundle = read(music_to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle.manifest == draft.manifest
    assert bundle.jsonl_files == {TRACKS: music_to_read_bundle(draft).jsonl_files[TRACKS]}
    assert len(bundle.jsonl_files[TRACKS]) == 3
    assert bundle.vector_files == {}


def test_does_not_check_the_music_spec() -> None:
    """곡과 구간의 규격(필수 필드, 곡 ID의 형식, 범위, 참조)은 보지 않는다(ADR-048).

    그것은 app/admin/의 검증 로직이 한다.
    """
    draft = normal_music_bundle()
    draft.tracks[0] = {"id": "Track A", "duration_ms": -1}
    draft.tracks[1] = ["not", "an", "object"]
    draft.segments[0] = {"id": "a1", "track_id": "nowhere", "start_ms": 90, "end_ms": 10}
    draft.segments[1]["valence"] = 1.5
    draft.vectors[SEGMENT_VECTORS] = [("no-such-segment", [0.0, 0.0])]

    bundle = read(music_to_zip_bytes(draft))

    assert bundle.errors == []
    assert bundle == music_to_read_bundle(draft)


# --- TC-5.3.2 음악 묶음의 파일이나 줄을 읽지 못함 ----------------------------------------


def test_missing_segments_file_does_not_stop_reading_the_other_music_files() -> None:
    """TC-5.3.2: file이 segments.jsonl인 오류 하나이고, 곡 파일과 벡터 파일은 읽은 값이 있다."""
    draft = normal_music_bundle()
    expected = music_to_read_bundle(draft)

    bundle = read(music_to_zip_bytes(draft, overrides={SEGMENTS: None}))

    assert error_keys(bundle) == [(SEGMENTS, None)]
    assert bundle.manifest == draft.manifest
    assert SEGMENTS not in bundle.jsonl_files
    assert bundle.jsonl_files == {TRACKS: expected.jsonl_files[TRACKS]}
    assert bundle.vector_files == expected.vector_files
    # 전제: 비교한 값이 비어 있지 않다.
    assert len(bundle.jsonl_files[TRACKS]) == 3
    assert len(bundle.vector_files[SEGMENT_VECTORS]) == 3


def test_bad_line_of_the_tracks_file_is_an_error_of_that_line_only() -> None:
    """TC-5.3.2: tracks.jsonl의 2번째 줄이 JSON이 아니면 line_no 2인 오류 하나이고, 1번째와
    3번째 줄은 읽은 값이 있다. 다른 파일도 그대로 읽는다.
    """
    draft = normal_music_bundle()
    lines = [json.dumps(value, ensure_ascii=False) for value in draft.tracks]
    lines[1] = "{" + BAD_LINE_MARKER
    content = ("\n".join(lines) + "\n").encode()
    expected = music_to_read_bundle(draft)

    bundle = read(music_to_zip_bytes(draft, overrides={TRACKS: content}))

    assert error_keys(bundle) == [(TRACKS, 2)]
    assert BAD_LINE_MARKER not in bundle.errors[0].reason
    assert bundle.jsonl_files[TRACKS] == [
        JsonLine(line_no=1, value=draft.tracks[0]),
        JsonLine(line_no=3, value=draft.tracks[2]),
    ]
    assert bundle.jsonl_files[SEGMENTS] == expected.jsonl_files[SEGMENTS]
    assert bundle.vector_files == expected.vector_files


def test_every_missing_music_file_is_an_error_of_its_own() -> None:
    bundle = read(
        music_to_zip_bytes(
            normal_music_bundle(),
            overrides={TRACKS: None, SEGMENTS: None, SEGMENT_VECTORS: None},
        )
    )

    assert error_keys(bundle) == [(TRACKS, None), (SEGMENTS, None), (SEGMENT_VECTORS, None)]
    assert bundle.manifest_read is True
    assert bundle.jsonl_files == {}
    assert bundle.vector_files == {}


# --- 음악 묶음의 파일에도 걸리는 기존 규칙 (ADR-045, ADR-050) ------------------------------


def test_music_bundle_over_the_size_limit_is_rejected_before_opening_any_entry(
    entry_open_counter: list[str],
) -> None:
    base = declared_total(music_to_zip_bytes(normal_music_bundle()))
    data = music_to_zip_bytes(
        normal_music_bundle(), extra={"padding.bin": b"\0" * (ONE_MB + 1 - base)}
    )
    assert declared_total(data) == ONE_MB + 1
    entry_open_counter.clear()

    bundle = read(data, limit=ONE_MB)

    assert error_keys(bundle) == [("", None)]
    assert_unread_bundle(bundle)
    assert entry_open_counter == []


@pytest.mark.parametrize("compress_type", UNBOUNDED_METHODS)
def test_music_jsonl_compressed_with_a_method_that_cannot_be_bounded_is_not_opened(
    compress_type: int, opened_entries: list[str]
) -> None:
    draft = normal_music_bundle()
    data = recompressed(music_to_zip_bytes(draft), TRACKS, compress_type)
    opened_entries.clear()

    bundle = read(data)

    assert error_keys(bundle) == [(TRACKS, None)]
    assert TRACKS not in opened_entries
    expected = music_to_read_bundle(draft)
    assert bundle.jsonl_files == {SEGMENTS: expected.jsonl_files[SEGMENTS]}
    assert bundle.vector_files == expected.vector_files


def test_segments_file_name_with_a_folder_in_manifest_is_not_read(
    opened_entries: list[str],
) -> None:
    draft = normal_music_bundle()
    draft.manifest["files"]["segments"] = "data/segments.jsonl"
    data = music_to_zip_bytes(draft)
    assert "data/segments.jsonl" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    opened_entries.clear()

    bundle = read(data)

    assert error_keys(bundle) == [("data/segments.jsonl", None)]
    assert "data/segments.jsonl" not in opened_entries
    expected = music_to_read_bundle(normal_music_bundle())
    assert bundle.jsonl_files == {TRACKS: expected.jsonl_files[TRACKS]}
    assert bundle.vector_files == expected.vector_files


def test_music_bundle_is_read_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    draft = normal_music_bundle()
    data = music_to_zip_bytes(draft)

    with files_cannot_be_created(monkeypatch) as file_calls:
        bundle = read(data)

    assert file_calls == []
    assert bundle == music_to_read_bundle(draft)
