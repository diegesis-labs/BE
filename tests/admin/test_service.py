"""묶음 적재 service의 테스트(E3 S3.4의 TC-3.4.1 ~ TC-3.4.8, E5 S5.4의 TC-5.4.1 ~ TC-5.4.10).

가짜 BundleReader와 가짜 BookStore(tests/support/bundles.py), 가짜 MusicStore와 가짜
ObjectStorage(tests/support/music.py)를 끼운다. zip과 데이터베이스와 네트워크를 쓰지 않는다. 책
묶음은 normal_bundle()(Epic 3 testcase.md 머리의 "정상 묶음")을, 음악 묶음은
normal_music_bundle()(Epic 5 testcase.md 머리의 "정상 묶음")을 한 곳씩 바꿔 to_read_bundle()과
music_to_read_bundle()로 만든다. 어댑터가 읽지 못한 줄과 파일은, 읽은 묶음에서 그 줄이나 파일을 빼고
어댑터가 냈을 오류를 errors에 넣어 만든다(app/core/ports.py의 ReadBundle의 약속).

검증의 규칙은 tests/admin/test_validation*.py와 test_music_validation*.py가 본다. 여기서는 service가
검증을 언제 부르고 그 결과를 어떻게 쓰는지를 본다. 그래서 기대하는 값은 같은 입력으로
validate_book_bundle이나 validate_music_bundle을 직접 불러 얻는다.
"""

import ast
import dataclasses
import logging
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from app.admin import service as service_module
from app.admin.music_validation import MusicValidation, validate_music_bundle
from app.admin.service import BundleLoadResult, BundleService, MusicLoadResult
from app.admin.validation import (
    BookValidation,
    IgnoredField,
    NormalizedEmbeddings,
    validate_book_bundle,
)
from app.core.errors import AppError
from app.core.ports import (
    BookToStore,
    BundleError,
    EmbeddingModelInfo,
    LoadedTrack,
    ObjectStorageError,
    ReadBundle,
    SavedTrackVersion,
    TrackToStore,
)
from tests.support.bundles import (
    SEEDED_MODELS,
    BundleDraft,
    FakeBookStore,
    FakeBundleReader,
    normal_book_to_store,
    normal_bundle,
    to_read_bundle,
    unit_vector,
    vector_file_name,
)
from tests.support.music import FakeMusicStore, FakeObjectStorage
from tests.support.music_bundles import (
    SEGMENTS_FILE,
    TRACKS_FILE,
    MusicBundleDraft,
    music_to_read_bundle,
    normal_audio_keys,
    normal_music_bundle,
    segment_vector_file_name,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = REPO_ROOT / "app" / "admin" / "service.py"
SERVICE_LOGGER = "app.admin.service"

# 가짜 reader는 바이트를 읽지 않는다. service가 받은 바이트를 그대로 넘기는지만 본다.
DATA = b"PK\x03\x04 bytes of an uploaded bundle"
MANIFEST = "manifest.json"
SENTENCES = "sentences.jsonl"
SCENES = "scenes.jsonl"
MUQ_VECTORS = vector_file_name("muq-mulan")

BUNDLE_INVALID = (422, "BUNDLE_INVALID", "묶음이 규격에 맞지 않습니다.")


def make_service(
    reader: FakeBundleReader,
    store: FakeBookStore,
    *,
    schema_version_no: int = 1,
    music_store: FakeMusicStore | None = None,
    object_storage: FakeObjectStorage | None = None,
) -> BundleService:
    """책 묶음의 테스트가 쓰는 service. 음악 쪽의 가짜는 따로 주지 않으면 빈 가짜다."""
    return BundleService(
        reader=reader,
        store=store,
        book_schema_version_no=schema_version_no,
        music_store=FakeMusicStore() if music_store is None else music_store,
        object_storage=FakeObjectStorage() if object_storage is None else object_storage,
        music_schema_version_no=1,
    )


async def rejected(service: BundleService) -> list[dict[str, Any]]:
    """load가 BUNDLE_INVALID(422)로 끝나는지 확인하고 그 detail을 돌려준다.

    다른 예외(AttributeError 같은 것)로 끝나면 pytest.raises가 그 예외를 그대로 올려 실패한다.
    """
    with pytest.raises(AppError) as exc_info:
        await service.load(DATA)
    error = exc_info.value
    assert (error.status_code, error.code, error.message) == BUNDLE_INVALID
    assert isinstance(error.detail, list)
    return error.detail


def detail_item(error: BundleError) -> dict[str, object]:
    """docs/API.md 4.9절의 오류 항목. line_no는 있을 때만 키를 넣는다."""
    item: dict[str, object] = {"file": error.file, "reason": error.reason}
    if error.line_no is not None:
        item["line_no"] = error.line_no
    return item


def places(detail: list[dict[str, Any]]) -> list[tuple[str, int | None]]:
    return [(item["file"], item.get("line_no")) for item in detail]


def validate(bundle: ReadBundle, *, schema_version_no: int = 1) -> BookValidation:
    return validate_book_bundle(
        bundle, registered_models=SEEDED_MODELS, accepted_schema_version_no=schema_version_no
    )


def without_line(bundle: ReadBundle, file: str, line_no: int) -> ReadBundle:
    """어댑터가 그 줄을 읽지 못한 것처럼, 읽은 묶음의 줄 목록에서 그 줄을 뺀다."""
    lines = [line for line in bundle.jsonl_files[file] if line.line_no != line_no]
    assert len(lines) == len(bundle.jsonl_files[file]) - 1
    return dataclasses.replace(bundle, jsonl_files={**bundle.jsonl_files, file: lines})


def without_vector_file(bundle: ReadBundle, file: str) -> ReadBundle:
    """어댑터가 그 벡터 파일을 읽지 못한 것처럼, 읽은 묶음에서 그 파일을 뺀다."""
    vector_files = {name: rows for name, rows in bundle.vector_files.items() if name != file}
    assert len(vector_files) == len(bundle.vector_files) - 1
    return dataclasses.replace(bundle, vector_files=vector_files)


def unread_manifest(*errors: BundleError) -> ReadBundle:
    """manifest.json을 읽지 못한 묶음. 어댑터는 이때 다른 파일을 읽지 않는다."""
    return ReadBundle(
        manifest_read=False, manifest=None, jsonl_files={}, vector_files={}, errors=list(errors)
    )


def scale_vector(
    draft: BundleDraft | MusicBundleDraft, file: str, row_no: int, factor: float
) -> None:
    """벡터 파일의 row_no번째 행의 값을 factor배로 바꾼다. 길이가 factor가 된다."""
    rows = draft.vectors[file]
    row_id, values = rows[row_no]
    rows[row_no] = (row_id, [factor * value for value in values])


# --- 음악 묶음의 도우미 ------------------------------------------------------------------

TRACKS = TRACKS_FILE
SEGMENTS = SEGMENTS_FILE
MUQ_SEGMENT_VECTORS = segment_vector_file_name("muq-mulan")

# 가짜 MusicStore가 정상 묶음을 저장한 결과로 돌려주는 것. track_a는 옛 묶음을 올린 뒤라 버전 2다.
SAVED_NORMAL = (
    SavedTrackVersion(id="track_a", version_no=2, is_new=False),
    SavedTrackVersion(id="track_b", version_no=1, is_new=True),
    SavedTrackVersion(id="track_c", version_no=1, is_new=True),
)


def music_reader(draft: MusicBundleDraft | None = None) -> FakeBundleReader:
    """음악 묶음을 오류 없이 읽은 결과를 돌려주는 가짜 reader. 주지 않으면 정상 묶음이다."""
    return FakeBundleReader(music_to_read_bundle(normal_music_bundle() if draft is None else draft))


def make_music_service(
    reader: FakeBundleReader,
    music_store: FakeMusicStore | None = None,
    storage: FakeObjectStorage | None = None,
    *,
    book_store: FakeBookStore | None = None,
    schema_version_no: int = 1,
) -> BundleService:
    """음악 묶음의 테스트가 쓰는 service. 음원 저장소는 따로 주지 않으면 정상 묶음의 음원을 가진다.

    받는 책 묶음의 번호는 1로 두고, 받는 음악 묶음의 번호만 schema_version_no로 준다.
    """
    return BundleService(
        reader=reader,
        store=FakeBookStore() if book_store is None else book_store,
        book_schema_version_no=1,
        music_store=FakeMusicStore() if music_store is None else music_store,
        object_storage=FakeObjectStorage(normal_audio_keys()) if storage is None else storage,
        music_schema_version_no=schema_version_no,
    )


def validate_music(
    bundle: ReadBundle, *, loaded: Sequence[LoadedTrack] = (), schema_version_no: int = 1
) -> MusicValidation:
    return validate_music_bundle(
        bundle,
        registered_models=SEEDED_MODELS,
        accepted_schema_version_no=schema_version_no,
        loaded_tracks=loaded,
    )


def saves(music_store: FakeMusicStore) -> list[tuple[object, ...]]:
    """가짜 MusicStore의 저장 호출. "저장하지 않았다"는 이것이 빈 목록인 것으로 확인한다."""
    return [call for call in music_store.calls if call[0] == "save_track_versions"]


def finds(music_store: FakeMusicStore) -> list[tuple[object, ...]]:
    """가짜 MusicStore가 이미 적재된 곡을 찾으며 받은 호출. (이름, 곡 ID들, 음원 키들)의 모양."""
    return [call for call in music_store.calls if call[0] == "find_loaded_tracks"]


def share_calls(
    music_store: FakeMusicStore, storage: FakeObjectStorage
) -> list[tuple[object, ...]]:
    """두 가짜가 같은 목록에 호출을 남기게 하고 그 목록을 돌려준다.

    두 가짜는 불릴 때마다 자신의 calls에 호출을 더하므로, 같은 목록을 쥐여 주면 두 가짜 사이의
    호출 순서가 이 목록에 남는다.
    """
    calls: list[tuple[object, ...]] = []
    music_store.calls = calls
    storage.calls = calls
    return calls


def add_segment(
    draft: MusicBundleDraft, segment_id: str, track_id: str, start_ms: int, end_ms: int
) -> None:
    """구간 줄 하나를 더하고, 모든 벡터 파일에 그 구간의 길이 1인 벡터를 하나씩 더한다."""
    draft.segments.append(
        {"id": segment_id, "track_id": track_id, "start_ms": start_ms, "end_ms": end_ms}
    )
    for file_no, rows in enumerate(draft.vectors.values()):
        rows.append(
            (segment_id, unit_vector(len(rows[0][1]), seed=9000 + 100 * file_no + len(rows)))
        )


class StoreBroke(Exception):
    """가짜 저장소가 저장하는 도중에 던지는 예외."""


class ThreadRecordingBookStore(FakeBookStore):
    """불린 스레드의 식별자를 메서드마다 남기는 가짜 저장소."""

    def __init__(self) -> None:
        super().__init__()
        self.thread_ids: list[int] = []

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        self.thread_ids.append(threading.get_ident())
        return await super().list_embedding_models()

    async def save_book_version(self, book: BookToStore) -> int:
        self.thread_ids.append(threading.get_ident())
        return await super().save_book_version(book)


# --- TC-3.4.1 정상 묶음 -----------------------------------------------------------------


async def test_loads_normal_bundle_and_saves_the_validated_book() -> None:
    bundle = to_read_bundle(normal_bundle())
    reader = FakeBundleReader(bundle)
    store = FakeBookStore(version_no=3)

    result = await make_service(reader, store).load(DATA)

    assert result == BundleLoadResult(
        bundle_type="book",
        book_id="sample-novel",
        version_no=3,
        ignored_fields=(),
        normalized_embeddings=(),
    )
    expected = validate(bundle)
    assert expected.book is not None
    assert store.saved_books == [expected.book]
    assert store.saved_books == [normal_book_to_store()]
    assert store.calls == ["list_embedding_models", "save_book_version"]
    assert reader.received == [DATA]


async def test_result_carries_ignored_fields_and_normalized_embeddings_of_the_validation() -> None:
    draft = normal_bundle()
    draft.manifest["book"]["subtitle"] = "부제"
    draft.scenes[0]["literary_tags"] = ["quiet"]
    scale_vector(draft, MUQ_VECTORS, 0, 2.0)
    scale_vector(draft, MUQ_VECTORS, 2, 0.5)
    bundle = to_read_bundle(draft)
    store = FakeBookStore(version_no=2)

    result = await make_service(FakeBundleReader(bundle), store).load(DATA)

    expected = validate(bundle)
    assert set(expected.ignored_fields) == {
        IgnoredField(file=MANIFEST, field="book.subtitle"),
        IgnoredField(file=SCENES, field="literary_tags"),
    }
    assert expected.normalized_embeddings == (NormalizedEmbeddings(file=MUQ_VECTORS, count=2),)
    assert isinstance(result, BundleLoadResult)
    assert result.ignored_fields == expected.ignored_fields
    assert result.normalized_embeddings == expected.normalized_embeddings
    assert (result.book_id, result.version_no) == ("sample-novel", 2)
    # 저장소에는 정규화를 마친 벡터가 간다.
    assert store.saved_books == [expected.book]


# --- TC-3.4.2 오류가 있으면 저장하지 않는다 ----------------------------------------------


async def test_invalid_bundle_is_rejected_without_saving() -> None:
    draft = normal_bundle()
    draft.scenes[0]["valence"] = 1.5
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(to_read_bundle(draft)), store))

    assert places(detail) == [(SCENES, 1)]
    assert "valence" in detail[0]["reason"]
    assert store.saved_books == []
    assert store.calls.count("save_book_version") == 0


# --- TC-3.4.3 읽기의 오류가 있어도 읽은 부분은 검증한다 --------------------------------


async def test_read_errors_and_validation_errors_of_what_was_read_are_both_reported() -> None:
    draft = normal_bundle()
    draft.scenes[0]["valence"] = 1.5
    read_error = BundleError(file=SCENES, reason="JSON으로 읽을 수 없는 줄입니다.", line_no=3)
    bundle = without_line(to_read_bundle(draft, errors=[read_error]), SCENES, 3)
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(bundle), store))

    validation_errors = validate(bundle).errors
    assert [(error.file, error.line_no) for error in validation_errors] == [(SCENES, 1)]
    assert "valence" in validation_errors[0].reason
    # 읽기의 오류가 먼저, 검증의 오류가 다음이다.
    assert detail == [detail_item(read_error), *(detail_item(e) for e in validation_errors)]
    assert store.saved_books == []


# --- TC-3.4.4 manifest.json을 읽지 못했을 때 ---------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(BundleError(file=MANIFEST, reason="manifest.json이 없습니다."), id="manifest"),
        pytest.param(BundleError(file="", reason="zip 파일로 읽을 수 없습니다."), id="not-zip"),
    ],
)
async def test_unread_manifest_is_rejected_with_reader_errors_only(
    monkeypatch: pytest.MonkeyPatch, error: BundleError
) -> None:
    validation_calls: list[ReadBundle] = []

    def spy(bundle: ReadBundle, **kwargs: Any) -> BookValidation:
        validation_calls.append(bundle)
        return validate_book_bundle(bundle, **kwargs)

    monkeypatch.setattr(service_module, "validate_book_bundle", spy)
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(unread_manifest(error)), store))

    assert detail == [{"file": error.file, "reason": error.reason}]
    assert validation_calls == []
    assert store.calls == []


def read_without_scenes(draft: BundleDraft) -> tuple[ReadBundle, BundleError]:
    """적힌 장면 파일을 읽지 못한 책 묶음과 그 읽기 오류. 어댑터는 종류를 보지 않고 다 읽는다."""
    read_error = BundleError(file=SCENES, reason="묶음의 최상위에 scenes.jsonl이(가) 없습니다.")
    bundle = dataclasses.replace(
        to_read_bundle(draft, errors=[read_error]),
        jsonl_files={SENTENCES: to_read_bundle(draft).jsonl_files[SENTENCES]},
    )
    return bundle, read_error


@pytest.mark.parametrize(
    ("key", "value"),
    [
        pytest.param("bundle_type", "audio", id="unknown-kind"),
        pytest.param("schema_version_no", 2, id="version-2"),
    ],
)
async def test_unacceptable_kind_or_version_is_the_one_manifest_error_without_read_errors(
    key: str, value: object
) -> None:
    """받을 수 없는 종류나 버전은 manifest.json의 오류 하나로 끝낸다(1차 리뷰 BEH-1).

    어댑터는 종류를 판정하기 전에 적힌 파일을 모두 읽으므로, 다른 파일의 읽기 오류도 함께 온다.
    그 파일은 검사하지 않는 파일이므로 그 오류도 응답하지 않는다(E3 S3.3, docs/API.md 4.9절).
    bundle_type이 music인 묶음은 음악 묶음의 길로 가므로 여기에 넣지 않는다(아래의 테스트).
    """
    draft = normal_bundle()
    draft.manifest[key] = value
    bundle, _ = read_without_scenes(draft)
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(bundle), store))

    [stop] = validate(bundle).errors
    assert stop.file == MANIFEST
    assert detail == [detail_item(stop)]
    assert store.saved_books == []


async def test_book_shaped_bundle_marked_music_is_checked_as_a_music_bundle() -> None:
    """bundle_type이 music이면 음악 묶음의 길로 가서 음악 묶음의 규격으로 검증한다(E5 S5.4).

    여전히 BUNDLE_INVALID이고 BookStore를 부르지 않지만, detail은 음악 묶음 검증의 오류다. 음악 묶음
    검증은 종류와 버전을 받으므로 멈추지 않고 manifest.json을 끝까지 본다. files.scenes는 음악
    묶음의 규격에 없는 키이므로, 그 파일을 읽지 못한 오류는 응답하지 않는다(1차 리뷰 BEH-1).
    """
    draft = normal_bundle()
    draft.manifest["bundle_type"] = "music"
    bundle, _ = read_without_scenes(draft)
    store = FakeBookStore()
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(normal_audio_keys())

    detail = await rejected(
        make_service(
            FakeBundleReader(bundle), store, music_store=music_store, object_storage=storage
        )
    )

    music_validation = validate_music(bundle)
    assert not music_validation.stopped
    assert [(error.file, error.line_no) for error in music_validation.errors] == [
        (MANIFEST, None),
        (MANIFEST, None),
    ]
    assert detail == [detail_item(error) for error in music_validation.errors]
    assert store.calls == []
    assert store.saved_books == []
    assert storage.calls == []
    assert saves(music_store) == []


# --- 1차 리뷰 BEH-1 규격에 없는 키가 가리키는 파일의 읽기 오류 -----------------------------

OUTSIDE_SPEC_FILE = "not-here.jsonl"


def read_with_unread_outside_file(draft: BundleDraft) -> tuple[ReadBundle, BundleError]:
    """files.tracks(책 묶음의 규격에 없는 키)에 적힌 파일을 어댑터가 읽지 못한 책 묶음과 그 오류."""
    draft.manifest["files"]["tracks"] = OUTSIDE_SPEC_FILE
    read_error = BundleError(
        file=OUTSIDE_SPEC_FILE, reason="묶음의 최상위에 not-here.jsonl이(가) 없습니다."
    )
    return to_read_bundle(draft, errors=[read_error]), read_error


async def test_unread_file_outside_the_book_spec_neither_blocks_nor_is_reported() -> None:
    """규격에 없는 키는 무시한 필드다. 그 키가 가리키는 파일을 읽지 못했다고 책 묶음을 거부하지
    않는다(docs/AI_CONTRACT.md 2절). Epic 3의 어댑터는 그 파일을 읽지 않았으므로 결과가 같다."""
    bundle, _ = read_with_unread_outside_file(normal_bundle())
    store = FakeBookStore()

    result = await make_service(FakeBundleReader(bundle), store).load(DATA)

    assert isinstance(result, BundleLoadResult)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="files.tracks"),)
    assert store.saved_books == [normal_book_to_store()]


async def test_rejected_book_does_not_report_the_unread_file_outside_the_spec() -> None:
    draft = normal_bundle()
    draft.scenes[0]["valence"] = 1.5
    bundle, _ = read_with_unread_outside_file(draft)

    detail = await rejected(make_service(FakeBundleReader(bundle), FakeBookStore()))

    assert places(detail) == [(SCENES, 1)]


async def test_unread_book_file_is_reported_even_if_a_key_outside_the_spec_names_it_too() -> None:
    """가드. 규격에 있는 키(files.scenes)가 가리키는 파일이면, 규격에 없는 키도 같은 이름을
    가리키더라도 그 파일의 읽기 오류다."""
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = SCENES
    bundle, read_error = read_without_scenes(draft)
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(bundle), store))

    assert detail == [detail_item(read_error)]
    assert store.saved_books == []


@pytest.mark.parametrize(
    "manifest",
    [
        pytest.param({"schema_version_no": 1}, id="no-kind"),
        pytest.param({"bundle_type": "audio", "schema_version_no": 1}, id="unknown-kind"),
        pytest.param({"bundle_type": "Music", "schema_version_no": 1}, id="capitalized"),
        pytest.param({"bundle_type": ["music"], "schema_version_no": 1}, id="kind-in-a-list"),
        pytest.param([{"bundle_type": "music", "schema_version_no": 1}], id="not-an-object"),
    ],
)
async def test_anything_but_a_music_manifest_goes_the_book_way(manifest: object) -> None:
    """manifest.json이 객체이고 bundle_type이 "music"일 때만 음악 묶음의 길로 간다.

    그 밖의 모든 경우는 책 묶음의 길로 가서, 책 묶음 검증이 manifest.json의 오류 하나로
    거부한다(Epic 3의 동작). 음악 쪽의 저장소와 음원 저장소는 부르지 않는다.
    """
    draft = normal_bundle()
    draft.manifest = manifest
    bundle = to_read_bundle(draft)
    store = FakeBookStore()
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(normal_audio_keys())

    detail = await rejected(
        make_service(
            FakeBundleReader(bundle), store, music_store=music_store, object_storage=storage
        )
    )

    book_validation = validate(bundle)
    assert book_validation.stopped
    assert detail == [detail_item(error) for error in book_validation.errors]
    assert places(detail) == [(MANIFEST, None)]
    assert store.calls == ["list_embedding_models"]
    assert music_store.calls == []
    assert storage.calls == []


def read_without_scenes_file(draft: BundleDraft) -> tuple[ReadBundle, BundleError]:
    """manifest.json은 읽었고, 적힌 장면 파일이 묶음에 없어 읽지 못한 묶음과 그 읽기 오류."""
    error = BundleError(file=SCENES, reason="묶음의 최상위에 scenes.jsonl이(가) 없습니다.")
    read = to_read_bundle(draft, errors=[error])
    return dataclasses.replace(read, jsonl_files={SENTENCES: read.jsonl_files[SENTENCES]}), error


def read_with_broken_vectors(draft: BundleDraft) -> tuple[ReadBundle, BundleError]:
    """manifest.json은 읽었고, 벡터 파일이 Parquet로 읽히지 않는 묶음과 그 읽기 오류."""
    error = BundleError(file=MUQ_VECTORS, reason="Parquet 파일로 읽을 수 없습니다.")
    return without_vector_file(to_read_bundle(draft, errors=[error]), MUQ_VECTORS), error


@pytest.mark.parametrize(
    "make_bundle",
    [
        pytest.param(read_without_scenes_file, id="named-file-missing"),
        pytest.param(read_with_broken_vectors, id="broken-parquet"),
    ],
)
async def test_read_errors_alone_after_the_manifest_was_read_are_bundle_invalid(
    make_bundle: Any,
) -> None:
    """manifest.json은 읽었고 읽기의 오류만 있는 묶음도 422다(1차 리뷰 TST-2).

    검증은 읽지 못한 파일 때문에 따라 나오는 오류를 만들지 않으므로 검증의 오류가 없다. 그래서
    검증의 오류만 보고 거부하는 service는 저장할 책이 없어 500이 된다(AI_CONTRACT.md 5절,
    API.md 4.9절). 텍스트팀은 어느 파일이 빠졌는지 알 수 없게 된다.
    """
    bundle, read_error = make_bundle(normal_bundle())
    store = FakeBookStore()

    detail = await rejected(make_service(FakeBundleReader(bundle), store))

    assert validate(bundle).errors == ()
    assert detail == [detail_item(read_error)]
    assert store.saved_books == []


async def test_more_errors_than_a_common_cap_from_reader_and_validation_are_all_reported() -> None:
    """읽기와 검증을 거친 오류가 흔한 상한(1000)을 넘어도 모두 이 순서로 담는다(1차 리뷰 TST-4).

    문장 1200줄의 is_paragraph_start가 문자열이라 검증의 오류가 1200개이고, 그 뒤의 1100줄을
    어댑터가 읽지 못해 읽기의 오류가 1100개다. 읽지 못한 줄은 마지막 줄 뒤에 있으므로 따라 나오는
    오류가 없다.
    """
    draft = normal_bundle()
    draft.sentences.extend(
        {"idx": idx, "is_paragraph_start": "no", "text": f"문장 {idx}"} for idx in range(10, 1210)
    )
    read_errors = [
        BundleError(file=SENTENCES, reason="이 줄을 JSON으로 읽을 수 없습니다.", line_no=line_no)
        for line_no in range(1211, 2311)
    ]
    bundle = to_read_bundle(draft, errors=read_errors)

    detail = await rejected(make_service(FakeBundleReader(bundle), FakeBookStore()))

    validation_errors = validate(bundle).errors
    assert [(error.file, error.line_no) for error in validation_errors] == [
        (SENTENCES, line_no) for line_no in range(11, 1211)
    ]
    assert detail == [
        *(detail_item(error) for error in read_errors),
        *(detail_item(error) for error in validation_errors),
    ]
    assert len(detail) == 2300


async def test_errors_are_not_truncated_and_keep_the_order_of_the_reader() -> None:
    errors = [BundleError(file=MANIFEST, reason=f"읽기 오류 {n:03d}") for n in range(150)]

    detail = await rejected(
        make_service(FakeBundleReader(unread_manifest(*errors)), FakeBookStore())
    )

    assert detail == [{"file": MANIFEST, "reason": f"읽기 오류 {n:03d}"} for n in range(150)]


async def test_detail_items_have_line_no_only_when_the_error_has_one() -> None:
    draft = normal_bundle()
    draft.manifest["created_at"] = 20261124
    draft.scenes[1]["valence"] = 1.5
    bundle = to_read_bundle(draft)

    detail = await rejected(make_service(FakeBundleReader(bundle), FakeBookStore()))

    assert sorted(places(detail), key=str) == sorted([(MANIFEST, None), (SCENES, 2)], key=str)
    for item in detail:
        if item["file"] == SCENES:
            assert set(item) == {"file", "line_no", "reason"}
            assert item["line_no"] == 2
        else:
            # "line_no": null을 넣지 않고 키를 뺀다(docs/API.md 4.9절의 예시).
            assert set(item) == {"file", "reason"}


# --- TC-3.4.5 저장 중의 예외 -------------------------------------------------------------


async def test_exception_while_saving_propagates_as_is() -> None:
    failure = StoreBroke("저장소와의 연결이 끊겼습니다.")
    store = FakeBookStore(save_error=failure)

    with pytest.raises(StoreBroke) as exc_info:
        await make_service(FakeBundleReader(), store).load(DATA)

    assert exc_info.value is failure
    assert len(store.saved_books) == 1


# --- TC-3.4.6 등록된 모델은 적재할 때마다 저장소에서 읽는다 -----------------------------


async def test_registered_models_are_read_from_the_store_on_every_load() -> None:
    reader = FakeBundleReader(to_read_bundle(normal_bundle((("muq-mulan", 512), ("new-model", 4)))))
    store = FakeBookStore([EmbeddingModelInfo(name="muq-mulan", dim=512)])
    service = make_service(reader, store)

    detail = await rejected(service)

    assert places(detail) == [(MANIFEST, None)]
    assert "new-model" in detail[0]["reason"]
    assert store.saved_books == []

    store.models = [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="new-model", dim=4),
    ]
    result = await service.load(DATA)

    assert isinstance(result, BundleLoadResult)
    assert (result.book_id, result.version_no) == ("sample-novel", 1)
    assert [set(scene.embeddings) for scene in store.saved_books[0].scenes] == [
        {"muq-mulan", "new-model"}
    ] * 3
    assert store.calls == ["list_embedding_models", "list_embedding_models", "save_book_version"]


# --- ADR-049 받는 규격 버전 번호 ---------------------------------------------------------


async def test_accepted_schema_version_no_is_the_one_given_to_the_constructor() -> None:
    reader = FakeBundleReader(to_read_bundle(normal_bundle()))
    store = FakeBookStore()
    service = make_service(reader, store, schema_version_no=2)

    detail = await rejected(service)

    assert places(detail) == [(MANIFEST, None)]
    assert "schema_version_no" in detail[0]["reason"]
    assert store.saved_books == []

    draft = normal_bundle()
    draft.manifest["schema_version_no"] = 2
    reader.result = to_read_bundle(draft)
    result = await service.load(DATA)

    assert isinstance(result, BundleLoadResult)
    assert (result.book_id, result.version_no) == ("sample-novel", 1)
    assert len(store.saved_books) == 1


# --- TC-3.4.7 읽기와 검증은 이벤트 루프 밖에서 ------------------------------------------


async def test_reading_and_validation_run_off_the_event_loop_and_the_store_runs_on_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop_thread = threading.get_ident()
    validation_threads: list[int] = []

    def spy(bundle: ReadBundle, **kwargs: Any) -> BookValidation:
        validation_threads.append(threading.get_ident())
        return validate_book_bundle(bundle, **kwargs)

    monkeypatch.setattr(service_module, "validate_book_bundle", spy)
    reader = FakeBundleReader()
    store = ThreadRecordingBookStore()

    await make_service(reader, store).load(DATA)

    assert len(reader.thread_ids) == 1
    assert reader.thread_ids[0] != loop_thread
    assert len(validation_threads) == 1
    assert validation_threads[0] != loop_thread
    # 데이터베이스 세션은 스레드를 넘지 않는다. 저장소는 이벤트 루프에서 부른다.
    assert store.thread_ids == [loop_thread, loop_thread]


# --- 검증의 약속을 어긴 결과 --------------------------------------------------------------


async def test_validation_without_errors_and_without_book_is_an_unexpected_error_not_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # validate_book_bundle은 오류가 없으면 책을 돌려준다. 그 약속을 어긴 결과를 묶음의 문제로
    # 응답하거나 저장하지 않는다.
    def broken(bundle: ReadBundle, **kwargs: Any) -> BookValidation:
        return BookValidation(book=None, errors=(), ignored_fields=(), normalized_embeddings=())

    monkeypatch.setattr(service_module, "validate_book_bundle", broken)
    store = FakeBookStore()

    with pytest.raises(RuntimeError):
        await make_service(FakeBundleReader(), store).load(DATA)

    assert store.saved_books == []


# --- TC-3.4.8 로그 -----------------------------------------------------------------------

# 본문과 캡션에만 넣는 표시. 묶음의 다른 값과 로그의 다른 글자에는 나오지 않는다.
MARK = "QZXJ"


def marked_bundle() -> BundleDraft:
    """문장의 본문과 캡션에 MARK를 넣은 정상 묶음."""
    draft = normal_bundle()
    for no, sentence in enumerate(draft.sentences):
        sentence["text"] = f"{MARK} 문장의 본문 {no:02d}번, 로그에 나오면 안 된다."
    for no, scene in enumerate(draft.scenes):
        scene["caption"] = f"{MARK} caption {no:02d}, slow solo piano"
    return draft


def service_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == SERVICE_LOGGER]


def numbers_in(message: str) -> set[int]:
    return {int(number) for number in re.findall(r"\d+", message)}


def assert_no_text_or_caption_logged(caplog: pytest.LogCaptureFixture, draft: BundleDraft) -> None:
    texts = [caplog.text, *(record.getMessage() for record in caplog.records)]
    secrets = [MARK, *(s["text"] for s in draft.sentences), *(s["caption"] for s in draft.scenes)]
    for text in texts:
        for secret in secrets:
            assert secret not in text


async def test_success_logs_book_id_version_and_counts_without_text_or_caption(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    draft = marked_bundle()
    # 장면 3개, 무시한 필드 4개, 정규화한 벡터 2개, 버전 37. 수가 서로 겹치지 않게 둔다.
    draft.manifest["book"]["subtitle"] = "부제"
    draft.sentences[0]["speaker"] = "나"
    draft.scenes[0]["literary_tags"] = ["quiet"]
    draft.scenes[1]["mood"] = "warm"
    scale_vector(draft, MUQ_VECTORS, 0, 2.0)
    scale_vector(draft, MUQ_VECTORS, 1, 3.0)
    bundle = to_read_bundle(draft)
    expected = validate(bundle)
    assert len(expected.ignored_fields) == 4
    assert sum(item.count for item in expected.normalized_embeddings) == 2

    await make_service(FakeBundleReader(bundle), FakeBookStore(version_no=37)).load(DATA)

    loaded = [
        record
        for record in service_records(caplog)
        if record.levelno == logging.INFO and "sample-novel" in record.getMessage()
    ]
    assert len(loaded) == 1
    assert {37, 3, 4, 2} <= numbers_in(loaded[0].getMessage())
    assert_no_text_or_caption_logged(caplog, draft)


async def test_rejection_logs_error_count_without_text_caption_or_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    draft = marked_bundle()
    for scene in draft.scenes:
        scene["valence"] = 1.5
        scene["arousal"] = -1.5
    read_error = BundleError(file=MUQ_VECTORS, reason="Parquet 파일로 읽을 수 없습니다.")
    bundle = without_vector_file(to_read_bundle(draft, errors=[read_error]), MUQ_VECTORS)
    # 읽기의 오류 1개와 검증의 오류 6개.
    assert len(validate(bundle).errors) == 6

    detail = await rejected(make_service(FakeBundleReader(bundle), FakeBookStore()))

    assert len(detail) == 7
    assert any(7 in numbers_in(record.getMessage()) for record in service_records(caplog))
    assert_no_text_or_caption_logged(caplog, draft)
    for item in detail:
        assert item["reason"] not in caplog.text


async def test_rejection_of_unread_manifest_logs_error_count(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    errors = [BundleError(file=MANIFEST, reason=f"읽기 오류 {n}") for n in range(13)]

    await rejected(make_service(FakeBundleReader(unread_manifest(*errors)), FakeBookStore()))

    assert any(13 in numbers_in(record.getMessage()) for record in service_records(caplog))
    for error in errors:
        assert error.reason not in caplog.text


# --- TC-5.4.1 정상 음악 묶음 --------------------------------------------------------------


async def test_loads_normal_music_bundle_checking_the_audio_once_before_saving() -> None:
    bundle = music_to_read_bundle(normal_music_bundle())
    reader = FakeBundleReader(bundle)
    music_store = FakeMusicStore(saved=SAVED_NORMAL)
    storage = FakeObjectStorage(normal_audio_keys())
    calls = share_calls(music_store, storage)

    result = await make_music_service(reader, music_store, storage).load(DATA)

    assert result == MusicLoadResult(
        bundle_type="music",
        track_count=3,
        new_track_count=2,
        segment_count=3,
        tracks=SAVED_NORMAL,
        ignored_fields=(),
        normalized_embeddings=(),
    )
    # 저장소에서 읽는 둘은 그 사이의 순서를 따지지 않는다. 음원의 확인은 그 뒤에 한 번이고, 저장은
    # 음원을 확인한 뒤에 한 번이다.
    names = [str(call[0]) for call in calls]
    assert sorted(names[:2]) == ["find_loaded_tracks", "list_embedding_models"]
    assert names[2:] == ["find_missing_keys", "save_track_versions"]
    checked_keys = calls[2][1]
    assert isinstance(checked_keys, tuple)
    assert sorted(checked_keys) == sorted(normal_audio_keys())
    expected = validate_music(bundle)
    assert expected.tracks is not None
    assert calls[3] == ("save_track_versions", expected.tracks)
    assert [(track.id, track.storage_key, len(track.segments)) for track in expected.tracks] == [
        ("track_a", "audio/track_a.mp3", 2),
        ("track_b", "audio/track_b.mp3", 1),
        ("track_c", "audio/track_c.mp3", 0),
    ]
    assert reader.received == [DATA]


async def test_music_result_counts_saved_segments_and_carries_what_the_validation_found() -> None:
    """구간의 수는 저장한 구간의 합이다. 무시한 필드와 정규화한 벡터는 검증이 찾은 그대로다."""
    draft = normal_music_bundle()
    add_segment(draft, "a3", "track_a", 95000, 120000)
    add_segment(draft, "b2", "track_b", 70000, 100000)
    draft.tracks[0]["album"] = "Night Walks"
    draft.segments[0]["mood"] = "calm"
    scale_vector(draft, MUQ_SEGMENT_VECTORS, 0, 2.0)
    scale_vector(draft, MUQ_SEGMENT_VECTORS, 4, 0.5)
    bundle = music_to_read_bundle(draft)
    music_store = FakeMusicStore()

    result = await make_music_service(FakeBundleReader(bundle), music_store).load(DATA)

    expected = validate_music(bundle)
    assert set(expected.ignored_fields) == {
        IgnoredField(file=TRACKS, field="album"),
        IgnoredField(file=SEGMENTS, field="mood"),
    }
    assert expected.normalized_embeddings == (
        NormalizedEmbeddings(file=MUQ_SEGMENT_VECTORS, count=2),
    )
    assert result == MusicLoadResult(
        bundle_type="music",
        track_count=3,
        new_track_count=3,
        segment_count=5,
        tracks=(
            SavedTrackVersion(id="track_a", version_no=1, is_new=True),
            SavedTrackVersion(id="track_b", version_no=1, is_new=True),
            SavedTrackVersion(id="track_c", version_no=1, is_new=True),
        ),
        ignored_fields=expected.ignored_fields,
        normalized_embeddings=expected.normalized_embeddings,
    )
    # 저장소에는 정규화를 마친 벡터가 간다.
    assert saves(music_store) == [("save_track_versions", expected.tracks)]


async def test_music_result_tracks_are_in_the_order_the_store_returned() -> None:
    """곡의 목록은 저장이 돌려준 순서(곡 ID의 오름차순)다. 묶음의 줄 순서가 아니다."""
    draft = normal_music_bundle()
    draft.tracks = [draft.tracks[2], draft.tracks[0], draft.tracks[1]]
    music_store = FakeMusicStore()

    result = await make_music_service(music_reader(draft), music_store).load(DATA)

    assert isinstance(result, MusicLoadResult)
    [(_, saved_tracks)] = saves(music_store)
    assert isinstance(saved_tracks, tuple)
    assert [track.id for track in saved_tracks] == ["track_c", "track_a", "track_b"]
    assert [track.id for track in result.tracks] == ["track_a", "track_b", "track_c"]
    assert result.track_count == 3


async def test_music_ignored_fields_are_made_displayable() -> None:
    """무시한 필드의 이름에 든 짝이 없는 서로게이트는 응답에 담을 수 있는 글자로 바꾼다."""
    draft = normal_music_bundle()
    draft.tracks[0]["\ud800album"] = "Night Walks"

    result = await make_music_service(music_reader(draft)).load(DATA)

    assert result.ignored_fields == (IgnoredField(file=TRACKS, field="\\ud800album"),)


# --- TC-5.4.2, TC-5.4.3 오류가 있으면 음원을 확인하지 않는다 ------------------------------


def failing_storage() -> FakeObjectStorage:
    """부르면 ObjectStorageError를 던지는 가짜 음원 저장소. 불리면 BUNDLE_INVALID가 아니게 된다."""
    return FakeObjectStorage(normal_audio_keys(), error=ObjectStorageError("불리면 안 된다."))


async def test_invalid_music_bundle_is_rejected_without_asking_the_audio_storage() -> None:
    draft = normal_music_bundle()
    draft.segments[0]["valence"] = 1.5
    music_store = FakeMusicStore()
    storage = failing_storage()

    detail = await rejected(make_music_service(music_reader(draft), music_store, storage))

    assert places(detail) == [(SEGMENTS, 1)]
    assert "valence" in detail[0]["reason"]
    assert storage.calls == []
    assert saves(music_store) == []


@pytest.mark.parametrize(
    ("first_valence", "expected_places"),
    [
        pytest.param(None, [(SEGMENTS, 3)], id="read-error-only"),
        pytest.param(1.5, [(SEGMENTS, 3), (SEGMENTS, 1)], id="with-validation-error"),
    ],
)
async def test_read_errors_and_validation_errors_are_reported_without_asking_the_audio_storage(
    first_valence: float | None, expected_places: list[tuple[str, int]]
) -> None:
    draft = normal_music_bundle()
    if first_valence is not None:
        draft.segments[0]["valence"] = first_valence
    read_error = BundleError(file=SEGMENTS, reason="이 줄을 JSON으로 읽을 수 없습니다.", line_no=3)
    bundle = without_line(music_to_read_bundle(draft, errors=[read_error]), SEGMENTS, 3)
    music_store = FakeMusicStore()
    storage = failing_storage()

    detail = await rejected(make_music_service(FakeBundleReader(bundle), music_store, storage))

    # 읽기의 오류가 먼저, 검증의 오류가 다음이다.
    validation_errors = validate_music(bundle).errors
    assert detail == [detail_item(read_error), *(detail_item(e) for e in validation_errors)]
    assert places(detail) == expected_places
    if first_valence is not None:
        assert "valence" in detail[1]["reason"]
    assert storage.calls == []
    assert saves(music_store) == []


async def test_unacceptable_music_version_is_the_one_manifest_error_without_read_errors() -> None:
    """받을 수 없는 버전의 음악 묶음은 manifest.json의 오류 하나로 끝낸다. 책 묶음과 같다."""
    draft = normal_music_bundle()
    draft.manifest["schema_version_no"] = 2
    read_error = BundleError(file=SEGMENTS, reason="이 줄을 JSON으로 읽을 수 없습니다.", line_no=3)
    bundle = without_line(music_to_read_bundle(draft, errors=[read_error]), SEGMENTS, 3)
    music_store = FakeMusicStore()
    storage = failing_storage()

    detail = await rejected(make_music_service(FakeBundleReader(bundle), music_store, storage))

    music_validation = validate_music(bundle)
    assert music_validation.stopped
    [stop] = music_validation.errors
    assert detail == [detail_item(stop)]
    assert places(detail) == [(MANIFEST, None)]
    assert storage.calls == []
    assert saves(music_store) == []


# --- TC-5.4.4 저장소에 없는 음원 ---------------------------------------------------------


async def test_every_track_whose_audio_is_missing_is_an_error_on_its_line() -> None:
    music_store = FakeMusicStore()
    storage = FakeObjectStorage({"audio/track_a.mp3"})

    detail = await rejected(make_music_service(music_reader(), music_store, storage))

    assert places(detail) == [(TRACKS, 2), (TRACKS, 3)]
    assert "track_b.mp3" in detail[0]["reason"]
    assert "track_c.mp3" in detail[1]["reason"]
    assert [call[0] for call in storage.calls] == ["find_missing_keys"]
    assert saves(music_store) == []


async def test_missing_audio_errors_follow_the_line_order_of_the_tracks_file() -> None:
    """오류의 순서는 곡 파일의 줄 순서다. 곡 ID의 순서가 아니다."""
    draft = normal_music_bundle()
    draft.tracks = [draft.tracks[2], draft.tracks[0], draft.tracks[1]]
    storage = FakeObjectStorage({"audio/track_a.mp3"})

    detail = await rejected(make_music_service(music_reader(draft), storage=storage))

    assert places(detail) == [(TRACKS, 1), (TRACKS, 3)]
    assert "track_c.mp3" in detail[0]["reason"]
    assert "track_b.mp3" in detail[1]["reason"]


async def test_missing_audio_errors_name_the_tracks_file_written_in_the_manifest() -> None:
    draft = normal_music_bundle()
    draft.manifest["files"]["tracks"] = "songs.jsonl"
    storage = FakeObjectStorage({"audio/track_a.mp3", "audio/track_c.mp3"})

    detail = await rejected(make_music_service(music_reader(draft), storage=storage))

    assert places(detail) == [("songs.jsonl", 2)]
    assert "track_b.mp3" in detail[0]["reason"]


# --- TC-5.4.5, TC-5.4.6 저장소의 예외 ----------------------------------------------------


async def test_audio_storage_failure_propagates_as_is_and_nothing_is_saved() -> None:
    failure = ObjectStorageError("음원 저장소에 닿지 못했습니다.")
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(normal_audio_keys(), error=failure)

    with pytest.raises(ObjectStorageError) as exc_info:
        await make_music_service(music_reader(), music_store, storage).load(DATA)

    assert exc_info.value is failure
    assert [call[0] for call in storage.calls] == ["find_missing_keys"]
    assert saves(music_store) == []


async def test_exception_while_saving_music_propagates_as_is() -> None:
    failure = StoreBroke("저장소와의 연결이 끊겼습니다.")
    music_store = FakeMusicStore(save_error=failure)

    with pytest.raises(StoreBroke) as exc_info:
        await make_music_service(music_reader(), music_store).load(DATA)

    assert exc_info.value is failure
    assert len(saves(music_store)) == 1


# --- TC-5.4.7 이미 적재된 곡을 묻는 것과 묶음의 종류 ------------------------------------


async def test_loaded_tracks_are_asked_with_the_ids_and_audio_keys_of_the_bundle() -> None:
    music_store = FakeMusicStore()

    await make_music_service(music_reader(), music_store).load(DATA)

    [(_, track_ids, storage_keys)] = finds(music_store)
    assert isinstance(track_ids, tuple)
    assert isinstance(storage_keys, tuple)
    assert sorted(track_ids) == ["track_a", "track_b", "track_c"]
    assert sorted(storage_keys) == sorted(normal_audio_keys())


async def test_only_string_track_ids_are_asked_when_an_id_is_a_number() -> None:
    draft = normal_music_bundle()
    draft.tracks[1]["id"] = 2
    music_store = FakeMusicStore()
    storage = failing_storage()

    detail = await rejected(make_music_service(music_reader(draft), music_store, storage))

    [(_, track_ids, storage_keys)] = finds(music_store)
    assert isinstance(track_ids, tuple)
    assert isinstance(storage_keys, tuple)
    assert sorted(track_ids) == ["track_a", "track_c"]
    assert sorted(storage_keys) == sorted(normal_audio_keys())
    assert (TRACKS, 2) in places(detail)
    assert storage.calls == []


async def test_unread_manifest_touches_neither_store_nor_audio_storage() -> None:
    error = BundleError(file=MANIFEST, reason="manifest.json이 없습니다.")
    book_store = FakeBookStore()
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(normal_audio_keys())

    detail = await rejected(
        make_music_service(
            FakeBundleReader(unread_manifest(error)), music_store, storage, book_store=book_store
        )
    )

    assert detail == [{"file": MANIFEST, "reason": error.reason}]
    assert book_store.calls == []
    assert music_store.calls == []
    assert storage.calls == []


async def test_book_bundle_is_saved_by_the_book_store_without_music_store_or_audio_storage() -> (
    None
):
    """책 묶음은 음원 저장소를 쓸 수 없어도 적재된다(ADR-064)."""
    book_store = FakeBookStore()
    music_store = FakeMusicStore()
    storage = failing_storage()

    result = await make_service(
        FakeBundleReader(), book_store, music_store=music_store, object_storage=storage
    ).load(DATA)

    assert isinstance(result, BundleLoadResult)
    assert (result.bundle_type, result.book_id, result.version_no) == ("book", "sample-novel", 1)
    assert book_store.saved_books == [normal_book_to_store()]
    assert music_store.calls == []
    assert storage.calls == []


# --- TC-5.4.8 적재할 때마다 저장소에서 읽는다 --------------------------------------------


async def test_loaded_tracks_are_read_from_the_music_store_on_every_load() -> None:
    music_store = FakeMusicStore(
        loaded=[LoadedTrack(id="track_a", storage_key="audio/track_a_old.mp3")]
    )
    service = make_music_service(music_reader(), music_store)

    detail = await rejected(service)

    assert places(detail) == [(TRACKS, 1)]
    assert "track_a_old.mp3" in detail[0]["reason"]
    assert saves(music_store) == []

    music_store.loaded = []
    result = await service.load(DATA)

    assert isinstance(result, MusicLoadResult)
    assert result.track_count == 3
    assert len(finds(music_store)) == 2
    assert len(saves(music_store)) == 1


async def test_registered_models_are_read_from_the_music_store_on_every_load() -> None:
    reader = music_reader(normal_music_bundle((("muq-mulan", 512), ("new-model", 4))))
    music_store = FakeMusicStore(models=[EmbeddingModelInfo(name="muq-mulan", dim=512)])
    service = make_music_service(reader, music_store)

    detail = await rejected(service)

    assert places(detail) == [(MANIFEST, None)]
    assert "new-model" in detail[0]["reason"]
    assert saves(music_store) == []

    music_store.models = [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="new-model", dim=4),
    ]
    result = await service.load(DATA)

    assert isinstance(result, MusicLoadResult)
    [(_, saved_tracks)] = saves(music_store)
    assert isinstance(saved_tracks, tuple)
    tracks: tuple[TrackToStore, ...] = saved_tracks
    assert [set(segment.embeddings) for track in tracks for segment in track.segments] == [
        {"muq-mulan", "new-model"}
    ] * 3
    assert [call[0] for call in music_store.calls].count("list_embedding_models") == 2


# --- ADR-049 받는 음악 묶음의 규격 버전 번호 ---------------------------------------------


async def test_accepted_music_schema_version_no_is_the_music_one_given_to_the_constructor() -> None:
    """음악 묶음에는 받는 음악 묶음의 번호를 쓴다. 책 묶음의 번호(1)가 아니다."""
    reader = music_reader()
    music_store = FakeMusicStore()
    service = make_music_service(reader, music_store, schema_version_no=2)

    detail = await rejected(service)

    assert places(detail) == [(MANIFEST, None)]
    assert "schema_version_no" in detail[0]["reason"]
    assert saves(music_store) == []

    draft = normal_music_bundle()
    draft.manifest["schema_version_no"] = 2
    reader.result = music_to_read_bundle(draft)
    result = await service.load(DATA)

    assert isinstance(result, MusicLoadResult)
    assert len(saves(music_store)) == 1


# --- TC-5.4.9 읽기, 검증, 음원의 확인은 이벤트 루프 밖에서 ------------------------------


class ThreadRecordingMusicStore(FakeMusicStore):
    """불린 스레드의 식별자를 메서드마다 남기는 가짜 MusicStore."""

    def __init__(self) -> None:
        super().__init__()
        self.thread_ids: list[int] = []

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        self.thread_ids.append(threading.get_ident())
        return await super().list_embedding_models()

    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]:
        self.thread_ids.append(threading.get_ident())
        return await super().find_loaded_tracks(track_ids=track_ids, storage_keys=storage_keys)

    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]:
        self.thread_ids.append(threading.get_ident())
        return await super().save_track_versions(tracks)


async def test_reading_validation_and_audio_check_run_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop_thread = threading.get_ident()
    validation_threads: list[int] = []

    def spy(bundle: ReadBundle, **kwargs: Any) -> MusicValidation:
        validation_threads.append(threading.get_ident())
        return validate_music_bundle(bundle, **kwargs)

    monkeypatch.setattr(service_module, "validate_music_bundle", spy)
    reader = music_reader()
    music_store = ThreadRecordingMusicStore()
    storage = FakeObjectStorage(normal_audio_keys())

    await make_music_service(reader, music_store, storage).load(DATA)

    assert len(reader.thread_ids) == 1
    assert reader.thread_ids[0] != loop_thread
    assert len(validation_threads) == 1
    assert validation_threads[0] != loop_thread
    assert len(storage.threads) == 1
    assert storage.threads[0] != loop_thread
    # 데이터베이스 세션은 스레드를 넘지 않는다. MusicStore는 이벤트 루프에서 부른다.
    assert music_store.thread_ids == [loop_thread] * 3


async def test_collecting_the_referenced_tracks_runs_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1차 리뷰 COR-4. 이미 적재된 곡을 묻기 전에 곡 파일의 모든 줄을 훑는 일도 묶음을 읽고 검증하는
    일이므로 스레드에서 돌린다(E5 S5.4). 큰 묶음에서 이벤트 루프를 1초 넘게 막을 수 있다."""
    loop_thread = threading.get_ident()
    collecting_threads: list[int] = []
    original = service_module.referenced_tracks

    def spy(bundle: ReadBundle) -> Any:
        collecting_threads.append(threading.get_ident())
        return original(bundle)

    monkeypatch.setattr(service_module, "referenced_tracks", spy)
    music_store = ThreadRecordingMusicStore()

    await make_music_service(music_reader(), music_store).load(DATA)

    assert len(collecting_threads) == 1
    assert collecting_threads[0] != loop_thread
    assert finds(music_store) == [
        (
            "find_loaded_tracks",
            ("track_a", "track_b", "track_c"),
            ("audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"),
        )
    ]


# --- 검증의 약속을 어긴 결과 (음악 묶음) --------------------------------------------------


async def test_music_validation_without_errors_and_without_tracks_is_an_unexpected_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # validate_music_bundle은 오류가 없으면 곡들을 돌려준다. 그 약속을 어긴 결과를 묶음의 문제로
    # 응답하거나, 음원 저장소에 묻거나, 저장하지 않는다.
    def broken(bundle: ReadBundle, **kwargs: Any) -> MusicValidation:
        return MusicValidation(
            tracks=None,
            track_line_nos={},
            tracks_file="",
            errors=(),
            ignored_fields=(),
            normalized_embeddings=(),
        )

    monkeypatch.setattr(service_module, "validate_music_bundle", broken)
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(normal_audio_keys())

    with pytest.raises(RuntimeError):
        await make_music_service(music_reader(), music_store, storage).load(DATA)

    assert storage.calls == []
    assert saves(music_store) == []


# --- TC-5.4.10 로그 (음악 묶음) ----------------------------------------------------------


def assert_no_track_text_logged(caplog: pytest.LogCaptureFixture, draft: MusicBundleDraft) -> None:
    """곡의 제목, 아티스트, 저작자 표기가 로그에 없다."""
    texts = [caplog.text, *(record.getMessage() for record in caplog.records)]
    secrets = ["Quiet Streets"] + [
        track[field] for track in draft.tracks for field in ("title", "artist", "attribution")
    ]
    for text in texts:
        for secret in secrets:
            assert secret not in text


async def test_music_success_logs_counts_without_titles_or_attributions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    # 곡 3개, 처음 적재한 곡 2개, 구간 5개, 무시한 필드 4개, 정규화한 벡터 6개. 수가 서로 겹치지
    # 않게 둔다.
    draft = normal_music_bundle((("muq-mulan", 512), ("test-random", 512)))
    add_segment(draft, "a3", "track_a", 95000, 120000)
    add_segment(draft, "b2", "track_b", 70000, 100000)
    draft.manifest["note"] = "first batch"
    draft.tracks[0]["album"] = "Night Walks"
    draft.tracks[1]["genre"] = "classical"
    draft.segments[0]["mood"] = "calm"
    for row_no in range(4):
        scale_vector(draft, MUQ_SEGMENT_VECTORS, row_no, 2.0)
    for row_no in range(2):
        scale_vector(draft, segment_vector_file_name("test-random"), row_no, 3.0)
    bundle = music_to_read_bundle(draft)
    expected = validate_music(bundle)
    assert len(expected.ignored_fields) == 4
    assert sum(item.count for item in expected.normalized_embeddings) == 6

    await make_music_service(FakeBundleReader(bundle), FakeMusicStore(saved=SAVED_NORMAL)).load(
        DATA
    )

    loaded = [record for record in service_records(caplog) if record.levelno == logging.INFO]
    assert len(loaded) == 1
    assert {3, 2, 5, 4, 6} <= numbers_in(loaded[0].getMessage())
    assert_no_track_text_logged(caplog, draft)


async def test_music_rejection_by_validation_logs_error_count_without_track_text_or_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    draft = normal_music_bundle()
    for segment in draft.segments:
        segment["valence"] = 1.5
        segment["arousal"] = -1.5
    draft.tracks[0]["duration_ms"] = 0
    # 구간의 오류 6개와 곡의 오류 1개.
    assert len(validate_music(music_to_read_bundle(draft)).errors) == 7

    detail = await rejected(make_music_service(music_reader(draft)))

    assert len(detail) == 7
    assert any(7 in numbers_in(record.getMessage()) for record in service_records(caplog))
    assert_no_track_text_logged(caplog, draft)
    for item in detail:
        assert item["reason"] not in caplog.text


async def test_music_rejection_for_missing_audio_logs_error_count_without_keys_or_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    draft = normal_music_bundle()

    detail = await rejected(make_music_service(music_reader(draft), storage=FakeObjectStorage()))

    assert len(detail) == 3
    assert any(3 in numbers_in(record.getMessage()) for record in service_records(caplog))
    assert_no_track_text_logged(caplog, draft)
    for item in detail:
        assert item["reason"] not in caplog.text
    for key in normal_audio_keys():
        assert key.removeprefix("audio/") not in caplog.text


# --- ADR-048 의존 방향 ------------------------------------------------------------------

SERVICE_PACKAGE = "app.admin"


def _absolute(module: str, level: int, package: str) -> str:
    """점 level개로 시작하는 상대 이름을 package 기준의 절대 이름으로 바꾼다."""
    parts = package.split(".")
    base = parts[: len(parts) - (level - 1)]
    return ".".join([*base, *([module] if module else [])])


def imported_names(source: str, package: str = SERVICE_PACKAGE) -> set[str]:
    """소스가 가져오는 것의 전체 이름. 함수 안의 import도 센다.

    `from a.b import c`는 a.b.c로 센다(c가 모듈일 수 있기 때문이다). 상대 import는 package를
    기준으로 절대 이름으로 바꾼다. `__import__(...)`를 부르면 "__import__"로 센다.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = (
                _absolute(node.module or "", node.level, package)
                if node.level
                else node.module or ""
            )
            found.update(f"{module}.{alias.name}" for alias in node.names)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__import__"
        ):
            found.add("__import__")
    return found


# service가 기대는 검증 로직의 모듈. 책 묶음의 검증(ADR-048)과 음악 묶음의 검증(ADR-066)이다.
VALIDATION_MODULES = ("app.admin.validation", "app.admin.music_validation")


def is_allowed_app_import(name: str) -> bool:
    """app/에서 가져와도 되는 것은 app/core/와 검증 로직의 두 모듈뿐이다(ADR-048, ADR-066)."""
    return name.startswith("app.core.") or any(
        name == module or name.startswith(f"{module}.") for module in VALIDATION_MODULES
    )


def app_imports(names: set[str]) -> set[str]:
    return {name for name in names if name == "app" or name.startswith("app.")}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from app.core.ports import BookStore", {"app.core.ports.BookStore"}),
        ("from app.core import config", {"app.core.config"}),
        ("import app.books.repository", {"app.books.repository"}),
        ("from . import validation", {"app.admin.validation"}),
        (
            "from .validation import validate_book_bundle",
            {"app.admin.validation.validate_book_bundle"},
        ),
        ("from ..adapters import bundle", {"app.adapters.bundle"}),
        ("def f():\n    import sqlalchemy\n    return sqlalchemy", {"sqlalchemy"}),
        ("__import__('app.books.repository')", {"__import__"}),
        ("text = 'import pyarrow'", set()),
    ],
)
def test_imported_names_detector(source: str, expected: set[str]) -> None:
    # 아래 검사가 import를 놓치면 service가 다른 기능 폴더를 import해도 초록이 된다.
    assert imported_names(source) == expected


@pytest.mark.parametrize(
    ("name", "allowed"),
    [
        ("app.core.ports.BookStore", True),
        ("app.core.errors.AppError", True),
        ("app.admin.validation.validate_book_bundle", True),
        ("app.admin.validation", True),
        ("app.admin.music_validation.validate_music_bundle", True),
        ("app.admin.validation_common.show", False),
        ("app.admin.validationx.thing", False),
        ("app.admin.music_validationx.thing", False),
        ("app.books.repository.BooksRepository", False),
        ("app.music.repository.MusicRepository", False),
        ("app.adapters.storage.R2ObjectStorage", False),
        ("app.adapters.bundle.ZipBundleReader", False),
        ("app.admin.router.router", False),
        ("app.core", False),
        ("app.corex.thing", False),
    ],
)
def test_is_allowed_app_import(name: str, allowed: bool) -> None:
    assert is_allowed_app_import(name) is allowed


def test_service_imports_only_core_and_validation_from_app() -> None:
    names = imported_names(SERVICE_PATH.read_text(encoding="utf-8"))

    assert {name for name in app_imports(names) if not is_allowed_app_import(name)} == set()
    assert "__import__" not in names


def test_service_does_not_read_settings() -> None:
    # 받는 규격 버전 번호는 생성자로 받는다. service는 설정을 읽지 않는다(ADR-049).
    names = imported_names(SERVICE_PATH.read_text(encoding="utf-8"))

    assert {name for name in names if name.startswith("app.core.config")} == set()


# service가 import하지 않는 것. 데이터베이스, 웹 프레임워크, 벡터 파일의 형식(ADR-046, ADR-048),
# 음원 저장소와 통신하는 도구(ADR-062, ADR-066)와 모듈을 문자열로 가져오는 importlib이다.
FORBIDDEN_IMPORTS = frozenset(
    {
        "sqlalchemy",
        "asyncpg",
        "fastapi",
        "starlette",
        "pyarrow",
        "httpx",
        "boto3",
        "botocore",
        "importlib",
    }
)


def test_service_imports_no_framework_storage_or_vector_format() -> None:
    names = imported_names(SERVICE_PATH.read_text(encoding="utf-8"))

    top_level = {name.split(".")[0] for name in names}
    assert top_level.isdisjoint(FORBIDDEN_IMPORTS), top_level & FORBIDDEN_IMPORTS


def test_service_does_not_know_the_name_of_the_audio_storage_technology() -> None:
    """service는 ObjectStorage 포트에만 기대며 R2나 boto3라는 이름을 모른다(ADR-066)."""
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert re.search(r"\bR2\b", source, flags=re.IGNORECASE) is None
    assert re.search(r"boto", source, flags=re.IGNORECASE) is None
    assert re.search(r"cloudflare", source, flags=re.IGNORECASE) is None
