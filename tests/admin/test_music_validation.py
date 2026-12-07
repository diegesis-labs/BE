"""음악 묶음을 검증하는 순수 로직의 테스트: 종류와 버전, manifest.json, tracks.jsonl, 음원 파일
이름.

TC-5.3.4(곡의 정보와 음원 키), TC-5.3.5 ~ TC-5.3.7, TC-5.3.13, TC-5.3.15, TC-5.3.16(곡의
문자열)을 옮겼다(ADR-043, ADR-044, ADR-049, ADR-061, ADR-062, ADR-065, ADR-066). 구간, 벡터 파일,
정규화, 무시한 필드는 tests/admin/test_music_validation_segments.py가 보며, 묶음을 바꾸는 도우미와
판정의 도우미는 이 파일의 것을 가져다 쓴다.

묶음은 tests/support/music_bundles.py의 normal_music_bundle()(testcase.md 머리의 "정상 묶음")을
한 곳씩 바꿔 music_to_read_bundle()로 넘긴다. zip과 데이터베이스와 저장소를 쓰지 않는다. 어댑터가
읽지 못한 줄과 파일은 책 묶음의 테스트와 같은 도우미(without_lines, without_file)로 만든다.

- "오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다
  (testcase.md 머리).
- reason은 글자 그대로 견주지 않고, 표에 적힌 필드 이름이나 값이 들어 있는지만 본다.
- 오류 목록 안의 순서는 판정하지 않는다. 다만 같은 입력에는 같은 순서여야 한다.
- 표에 "segments.jsonl을 가리키는 오류는 세지 않습니다"라고 적힌 행은 tracks.jsonl의 오류만 센다.
- manifest.json 안의 자리는 점으로 잇고, 목록의 항목은 0부터 센 위치로 적는다(put, drop). 줄은
  1부터 센 줄 번호로 적는다(put_field 등).
"""

import ast
import copy
import dataclasses
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest

from app.admin.music_validation import (
    ALLOWED_LICENSES,
    MusicValidation,
    ReferencedTracks,
    referenced_tracks,
    validate_music_bundle,
)
from app.admin.validation_common import IgnoredField
from app.core.ports import BundleError, EmbeddingModelInfo, LoadedTrack, ReadBundle, TrackToStore
from tests.admin.test_validation import (
    FORBIDDEN_IMPORTS,
    imported_modules,
    without_file,
    without_lines,
)
from tests.support.bundles import normal_bundle, to_read_bundle
from tests.support.music_bundles import (
    SEGMENTS_FILE,
    TRACKS_FILE,
    MusicBundleDraft,
    music_to_read_bundle,
    normal_music_bundle,
    segment_vector_file_name,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MUSIC_VALIDATION_PATH = REPO_ROOT / "app" / "admin" / "music_validation.py"

MANIFEST = "manifest.json"
TRACKS = TRACKS_FILE
SEGMENTS = SEGMENTS_FILE
MUQ_VECTORS = segment_vector_file_name("muq-mulan")

# 마이그레이션이 넣는 두 모델(testcase.md 머리). 순수 로직에는 등록된 모델의 목록을 인자로 넘긴다.
REGISTERED = (
    EmbeddingModelInfo(name="muq-mulan", dim=512),
    EmbeddingModelInfo(name="test-random", dim=512),
)

# 정상 묶음의 곡을 testcase.md 머리에 적힌 값 그대로 적었다.
# (id, title, artist, duration_ms, license, attribution, storage_key)
NORMAL_TRACK_VALUES = [
    (
        "track_a",
        "Quiet Streets",
        "Example Artist",
        180000,
        "CC-BY-4.0",
        "Quiet Streets by Example Artist, CC BY 4.0",
        "audio/track_a.mp3",
    ),
    (
        "track_b",
        "Moonlight Sonata",
        "Example Pianist",
        240000,
        "CC-PDM-1.0",
        "Moonlight Sonata, performed by Example Pianist",
        "audio/track_b.mp3",
    ),
    (
        "track_c",
        "Empty Room",
        "Example Artist",
        60000,
        "CC0-1.0",
        "Empty Room by Example Artist",
        "audio/track_c.mp3",
    ),
]

# 저장할 수 없는 글자(docs/AI_CONTRACT.md 2절). U+0000, 짝이 없는 앞쪽 서로게이트, 뒤쪽 서로게이트.
UNSTORABLE_CHARACTERS = [
    pytest.param("\x00", id="nul"),
    pytest.param("\ud800", id="high-surrogate"),
    pytest.param("\udfff", id="low-surrogate"),
]


def validate(
    bundle: ReadBundle,
    *,
    accepted: int = 1,
    models: Sequence[EmbeddingModelInfo] = REGISTERED,
    loaded: Sequence[LoadedTrack] = (),
) -> MusicValidation:
    return validate_music_bundle(
        bundle,
        registered_models=models,
        accepted_schema_version_no=accepted,
        loaded_tracks=loaded,
    )


def validate_draft(
    draft: MusicBundleDraft, *, accepted: int = 1, loaded: Sequence[LoadedTrack] = ()
) -> MusicValidation:
    return validate(music_to_read_bundle(draft), accepted=accepted, loaded=loaded)


def error_keys(result: MusicValidation) -> list[tuple[str, int | None]]:
    """오류마다 (file, line_no). reason은 글자 그대로 견주지 않는다."""
    return [(error.file, error.line_no) for error in result.errors]


def assert_single_error(result: MusicValidation, file: str, line_no: int | None) -> BundleError:
    """오류 하나: 그 file과 line_no의 항목이 정확히 하나이고 다른 항목이 없다. 곡은 없다."""
    assert error_keys(result) == [(file, line_no)], result.errors
    assert result.tracks is None
    return result.errors[0]


def assert_passes(result: MusicValidation) -> tuple[TrackToStore, ...]:
    """통과: 오류가 없고 곡이 있다."""
    assert result.errors == (), result.errors
    assert result.tracks is not None
    return result.tracks


def errors_on(result: MusicValidation, file: str, line_no: int | None) -> list[BundleError]:
    return [error for error in result.errors if (error.file, error.line_no) == (file, line_no)]


def track_of(tracks: Sequence[TrackToStore], track_id: str) -> TrackToStore:
    [track] = [track for track in tracks if track.id == track_id]
    return track


def track_values(track: TrackToStore) -> tuple[str, str, str, int, str, str, str]:
    """곡의 정보와 음원 키. 구간은 담지 않는다(구간은 test_music_validation_segments.py가 본다)."""
    return (
        track.id,
        track.title,
        track.artist,
        track.duration_ms,
        track.license,
        track.attribution,
        track.storage_key,
    )


def loaded(*pairs: tuple[str, str]) -> tuple[LoadedTrack, ...]:
    """이미 적재된 곡. (곡 ID, 음원 키)의 목록이다."""
    return tuple(LoadedTrack(id=track_id, storage_key=key) for track_id, key in pairs)


# --- 정상 묶음을 한 곳씩 바꾸는 도우미 ------------------------------------------------

Mutation = Callable[[MusicBundleDraft], None]
LinesFile = Literal["tracks", "segments"]


def changed(*mutations: Mutation) -> MusicBundleDraft:
    """정상 묶음에 mutations를 차례로 적용한 초안."""
    draft = normal_music_bundle()
    for mutate in mutations:
        mutate(draft)
    return draft


def combine(*mutations: Mutation) -> Mutation:
    """여러 곳을 함께 바꾼다."""

    def mutate(draft: MusicBundleDraft) -> None:
        for each in mutations:
            each(draft)

    return mutate


def _slot(root: Any, path: str) -> tuple[Any, Any]:
    """manifest 안의 path가 가리키는 자리의 (그것을 담은 객체나 목록, 열쇠)."""
    *parents, last = path.split(".")
    node = root
    for segment in parents:
        node = node[int(segment)] if isinstance(node, list) else node[segment]
    return node, (int(last) if isinstance(node, list) else last)


def put(path: str, value: Any) -> Mutation:
    """manifest.json의 path에 value를 넣는다. 있으면 바꾼다."""

    def mutate(draft: MusicBundleDraft) -> None:
        node, key = _slot(draft.manifest, path)
        node[key] = copy.deepcopy(value)

    return mutate


def drop(path: str) -> Mutation:
    """manifest.json에서 path의 필드를 뺀다."""

    def mutate(draft: MusicBundleDraft) -> None:
        node, key = _slot(draft.manifest, path)
        del node[key]

    return mutate


def replace_manifest(value: Any) -> Mutation:
    def mutate(draft: MusicBundleDraft) -> None:
        draft.manifest = copy.deepcopy(value)

    return mutate


def _lines(draft: MusicBundleDraft, file: LinesFile) -> list[Any]:
    return draft.tracks if file == "tracks" else draft.segments


def put_field(file: LinesFile, line_no: int, field: str, value: Any) -> Mutation:
    """file의 line_no번째 줄의 field에 value를 넣는다."""

    def mutate(draft: MusicBundleDraft) -> None:
        _lines(draft, file)[line_no - 1][field] = copy.deepcopy(value)

    return mutate


def drop_field(file: LinesFile, line_no: int, field: str) -> Mutation:
    def mutate(draft: MusicBundleDraft) -> None:
        del _lines(draft, file)[line_no - 1][field]

    return mutate


def replace_line(file: LinesFile, line_no: int, value: Any) -> Mutation:
    """file의 line_no번째 줄의 값을 통째로 바꾼다."""

    def mutate(draft: MusicBundleDraft) -> None:
        _lines(draft, file)[line_no - 1] = copy.deepcopy(value)

    return mutate


def set_lines(file: LinesFile, values: list[Any]) -> Mutation:
    def mutate(draft: MusicBundleDraft) -> None:
        _lines(draft, file)[:] = copy.deepcopy(values)

    return mutate


def reorder_tracks(*line_nos: int) -> Mutation:
    """곡 파일의 줄을 line_nos의 순서로 다시 놓는다."""

    def mutate(draft: MusicBundleDraft) -> None:
        draft.tracks[:] = [draft.tracks[line_no - 1] for line_no in line_nos]

    return mutate


def clear_vectors() -> Mutation:
    """모든 벡터 파일의 행을 비운다. 파일은 그대로 있다."""

    def mutate(draft: MusicBundleDraft) -> None:
        for rows in draft.vectors.values():
            rows.clear()

    return mutate


def rename_model(old: str, new: str) -> Mutation:
    """manifest.json에서 모델의 이름을 embedding_models와 files.embeddings의 키에서 함께 바꾼다.

    실제 묶음에서 이름을 잘못 적으면 두 곳이 함께 틀린다. 이름 하나만 바꾸면 두 곳의 짝이 어긋난다는
    오류가 함께 나와서, 이름을 대소문자나 공백을 맞춰 견주는 틀린 구현도 오류를 낸다.
    """

    def mutate(draft: MusicBundleDraft) -> None:
        for model in draft.manifest["embedding_models"]:
            if model["name"] == old:
                model["name"] = new
        embeddings = draft.manifest["files"]["embeddings"]
        embeddings[new] = embeddings.pop(old)

    return mutate


# --- TC-5.3.4 정상 묶음 -----------------------------------------------------------------


def test_normal_bundle_passes_with_the_tracks_as_in_the_bundle() -> None:
    """TC-5.3.4: 오류, 무시한 필드, 정규화한 벡터가 없다. 곡이 셋이고 곡마다의 정보와 음원 키가
    묶음의 값과 같다. track_line_nos가 1, 2, 3이다."""
    result = validate_draft(normal_music_bundle())

    tracks = assert_passes(result)
    assert result.ignored_fields == ()
    assert result.normalized_embeddings == ()
    assert result.stopped is False
    assert [track_values(track) for track in tracks] == NORMAL_TRACK_VALUES
    assert result.track_line_nos == {"track_a": 1, "track_b": 2, "track_c": 3}
    assert result.tracks_file == TRACKS


def test_tracks_keep_the_line_order_and_the_file_named_in_the_manifest() -> None:
    """곡은 묶음의 줄 순서이고, 곡 파일은 manifest.json의 files.tracks에 적힌 이름이다."""
    draft = changed(put("files.tracks", "songs.jsonl"), reorder_tracks(3, 1, 2))
    assert draft.tracks_file == "songs.jsonl"

    result = validate_draft(draft)

    tracks = assert_passes(result)
    assert [track.id for track in tracks] == ["track_c", "track_a", "track_b"]
    assert result.track_line_nos == {"track_c": 1, "track_a": 2, "track_b": 3}
    assert result.tracks_file == "songs.jsonl"


def test_each_model_of_the_registered_list_is_accepted() -> None:
    """등록된 두 모델의 벡터를 함께 담은 묶음도 통과한다."""
    draft = normal_music_bundle(models=(("muq-mulan", 512), ("test-random", 512)))

    tracks = assert_passes(validate_draft(draft))

    assert [track_values(track) for track in tracks] == NORMAL_TRACK_VALUES


# --- TC-5.3.5 manifest.json의 경우 ------------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 것). 표의 "오류" 행을 모두 옮겼다. 한 칸에 /로 나뉜 경우는
# 각각 한 케이스다. 모델의 이름은 한 곳만 바꾼 것과 두 곳을 함께 바꾼 것을 모두 본다.
MANIFEST_ERROR_CASES = [
    pytest.param(drop("created_at"), "created_at", id="created-at-missing"),
    pytest.param(drop("embedding_models"), "embedding_models", id="models-missing"),
    pytest.param(put("embedding_models", []), "embedding_models", id="models-empty"),
    pytest.param(put("embedding_models.0.name", "MuQ-MuLan"), "MuQ-MuLan", id="model-name-case"),
    pytest.param(
        put("embedding_models.0.name", "muq-mulan "), "muq-mulan ", id="model-name-trailing-space"
    ),
    pytest.param(
        rename_model("muq-mulan", "MuQ-MuLan"), "MuQ-MuLan", id="model-name-case-everywhere"
    ),
    pytest.param(
        rename_model("muq-mulan", "muq-mulan "),
        "muq-mulan ",
        id="model-name-trailing-space-everywhere",
    ),
    pytest.param(put("embedding_models.0.dim", 256), "dim", id="model-dim-256"),
    pytest.param(
        put("embedding_models", [{"name": "muq-mulan", "dim": 512}] * 2),
        "muq-mulan",
        id="model-twice",
    ),
    pytest.param(put("files.embeddings", {}), "muq-mulan", id="files-embeddings-missing-model"),
    pytest.param(
        put("files.embeddings.test-random", "segment_embeddings.test-random.parquet"),
        "test-random",
        id="files-embeddings-extra-model",
    ),
    pytest.param(drop("files"), "files", id="files-missing"),
    pytest.param(put("files", []), "files", id="files-list"),
    pytest.param(drop("files.tracks"), "files.tracks", id="files-tracks-missing"),
    pytest.param(put("files.segments", 7), "files.segments", id="files-segments-number"),
    pytest.param(put("schema_version_no", "1"), "schema_version_no", id="version-string"),
    pytest.param(replace_manifest([]), None, id="manifest-list"),
]


@pytest.mark.parametrize(("mutation", "in_reason"), MANIFEST_ERROR_CASES)
def test_manifest_case_is_rejected_with_manifest_errors(
    mutation: Mutation, in_reason: str | None
) -> None:
    """TC-5.3.5의 "오류" 행: manifest.json을 가리키는 오류가 하나 이상이고 다른 파일의 오류는 없다.

    오류는 모두 line_no가 없다.
    """
    result = validate_draft(changed(mutation))

    assert result.errors, "오류가 하나도 없다"
    assert all(error.file == MANIFEST and error.line_no is None for error in result.errors), (
        result.errors
    )
    assert result.tracks is None
    if in_reason is not None:
        assert any(in_reason in error.reason for error in result.errors), result.errors


def test_book_field_in_the_manifest_is_not_an_error() -> None:
    """TC-5.3.5의 마지막 행: 책 묶음의 필드인 book을 더해도 통과한다.

    이 행의 나머지 기대(무시한 필드에 book이 있다)는 무시한 필드를 모으는 구간의 테스트
    (test_music_validation_segments.py)가 본다.
    """
    draft = changed(put("book", {"id": "sample-novel", "title": "견본 소설"}))

    tracks = assert_passes(validate_draft(draft))

    assert [track_values(track) for track in tracks] == NORMAL_TRACK_VALUES


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(drop("files"), id="files-missing"),
        pytest.param(put("files", []), id="files-list"),
        pytest.param(drop("files.tracks"), id="files-tracks-missing"),
        pytest.param(put("files.tracks", 7), id="files-tracks-number"),
        pytest.param(put("files.tracks", None), id="files-tracks-null"),
    ],
)
def test_unknown_tracks_file_is_one_manifest_error(mutation: Mutation) -> None:
    """files.tracks가 문자열이 아니어서 어느 파일인지 알 수 없으면 manifest.json의 오류 하나만 낸다.

    곡 파일을 읽지 못했다거나 곡이 없다는 오류를 따라 내지 않는다. 곡 파일에 어긋난 줄이 있어도 어느
    파일인지 모르므로 검사하지 않는다.
    """
    draft = changed(mutation, put_field("tracks", 1, "artist", ""))

    assert_single_error(validate_draft(draft), MANIFEST, None)


@pytest.mark.parametrize("name", ["MuQ-MuLan", "muq-mulan ", " muq-mulan", "MUQ-MULAN"])
def test_model_names_are_compared_letter_for_letter(name: str) -> None:
    """모델의 이름은 대소문자를 맞추거나 앞뒤 공백을 떼지 않고 견준다(ADR-043).

    이름을 두 곳에서 함께 바꾸면 등록되지 않은 모델이라는 오류 하나이고 reason에 그 이름이 있다.
    """
    error = assert_single_error(
        validate_draft(changed(rename_model("muq-mulan", name))), MANIFEST, None
    )

    assert name in error.reason


def test_registered_models_come_from_the_argument() -> None:
    """등록된 모델은 인자로 받은 목록뿐이다. 목록에 없는 이름은 manifest.json의 오류 하나다."""
    draft = normal_music_bundle(models=(("extra-model", 4),))

    assert_passes(
        validate(music_to_read_bundle(draft), models=(EmbeddingModelInfo("extra-model", 4),))
    )
    error = assert_single_error(validate(music_to_read_bundle(draft)), MANIFEST, None)
    assert "extra-model" in error.reason


# --- TC-5.3.6 tracks.jsonl의 경우 -------------------------------------------------------

TRACK_ID_64 = "a" * 64
TRACK_ID_65 = "a" * 65
AUDIO_FILE_100 = "a" * 100
AUDIO_FILE_101 = "a" * 101

# (바꾼 곳, 오류가 나는 줄, reason에 들어 있어야 하는 것). 표의 "n번째 줄의 오류" 행을 모두 옮겼다.
# 한 칸에 /로 나뉜 경우는 각각 한 케이스다. "표에 없는 경우"라고 적은 것은 틀린 구현을 걸러 내려고
# 더한 케이스다.
TRACK_LINE_ERROR_CASES = [
    pytest.param(drop_field("tracks", 3, "id"), 3, "id", id="id-missing"),
    pytest.param(put_field("tracks", 3, "id", 7), 3, "id", id="id-number"),
    pytest.param(put_field("tracks", 3, "id", "Track_C"), 3, "Track_C", id="id-uppercase"),
    pytest.param(put_field("tracks", 3, "id", "track.c"), 3, "track.c", id="id-dot"),
    pytest.param(put_field("tracks", 3, "id", "track c"), 3, "track c", id="id-space"),
    pytest.param(put_field("tracks", 3, "id", ""), 3, "id", id="id-empty"),
    pytest.param(put_field("tracks", 3, "id", TRACK_ID_65), 3, "id", id="id-65-chars"),
    # 표에 없는 경우. re.match로 앞부분만 견주면 track_c!를 받고, `$`로 끝을 견주면 끝의 줄바꿈
    # 하나를 받는다. U+0000이 든 ID는 형식의 오류 하나이며, 저장할 수 없는 글자의 오류가 덧붙지
    # 않는다.
    pytest.param(put_field("tracks", 3, "id", "track_c!"), 3, "track_c!", id="id-trailing-bang"),
    pytest.param(put_field("tracks", 3, "id", "track_c\n"), 3, "id", id="id-trailing-newline"),
    pytest.param(put_field("tracks", 3, "id", "track_c\x00"), 3, "id", id="id-nul"),
    pytest.param(put_field("tracks", 3, "id", "track_a"), 3, "track_a", id="id-repeated"),
    pytest.param(drop_field("tracks", 2, "title"), 2, "title", id="title-missing"),
    pytest.param(put_field("tracks", 2, "title", 7), 2, "title", id="title-number"),
    pytest.param(drop_field("tracks", 2, "artist"), 2, "artist", id="artist-missing"),
    pytest.param(put_field("tracks", 2, "artist", ""), 2, "artist", id="artist-empty"),
    pytest.param(put_field("tracks", 2, "artist", None), 2, "artist", id="artist-null"),
    pytest.param(drop_field("tracks", 2, "license"), 2, "license", id="license-missing"),
    pytest.param(put_field("tracks", 2, "license", ""), 2, "license", id="license-empty"),
    pytest.param(
        drop_field("tracks", 2, "attribution"), 2, "attribution", id="attribution-missing"
    ),
    pytest.param(
        put_field("tracks", 2, "attribution", ""), 2, "attribution", id="attribution-empty"
    ),
    pytest.param(drop_field("tracks", 3, "duration_ms"), 3, "duration_ms", id="duration-missing"),
    pytest.param(
        put_field("tracks", 3, "duration_ms", "60000"), 3, "duration_ms", id="duration-string"
    ),
    pytest.param(
        put_field("tracks", 3, "duration_ms", 60000.5), 3, "duration_ms", id="duration-fraction"
    ),
    pytest.param(put_field("tracks", 3, "duration_ms", True), 3, "duration_ms", id="duration-true"),
    pytest.param(put_field("tracks", 3, "duration_ms", 0), 3, "duration_ms", id="duration-0"),
    pytest.param(put_field("tracks", 3, "duration_ms", -1), 3, "duration_ms", id="duration--1"),
    pytest.param(
        put_field("tracks", 3, "duration_ms", 2147483648),
        3,
        "duration_ms",
        id="duration-2147483648",
    ),
    # 2번째 줄의 duration_ms를 뺀 경우. b1(end_ms 70000)이 곡의 길이를 넘는다는 오류는 나오지
    # 않는다.
    pytest.param(
        drop_field("tracks", 2, "duration_ms"), 2, "duration_ms", id="duration-missing-line-2"
    ),
    pytest.param(drop_field("tracks", 3, "audio_file"), 3, "audio_file", id="audio-missing"),
    pytest.param(put_field("tracks", 3, "audio_file", 7), 3, "audio_file", id="audio-number"),
    pytest.param(
        put_field("tracks", 3, "audio_file", "Track_C.mp3"), 3, "audio_file", id="audio-uppercase"
    ),
    pytest.param(
        put_field("tracks", 3, "audio_file", "audio/track_c.mp3"),
        3,
        "audio_file",
        id="audio-with-folder",
    ),
    pytest.param(
        put_field("tracks", 3, "audio_file", "track c.mp3"), 3, "audio_file", id="audio-space"
    ),
    pytest.param(
        put_field("tracks", 3, "audio_file", "../track_c.mp3"),
        3,
        "audio_file",
        id="audio-parent-folder",
    ),
    pytest.param(put_field("tracks", 3, "audio_file", ""), 3, "audio_file", id="audio-empty"),
    pytest.param(
        put_field("tracks", 3, "audio_file", AUDIO_FILE_101), 3, "audio_file", id="audio-101-chars"
    ),
    # 표에 없는 경우. 곡 ID와 같은 이유로 fullmatch로 견주는지 본다.
    pytest.param(
        put_field("tracks", 3, "audio_file", "track_c.mp3!"),
        3,
        "audio_file",
        id="audio-trailing-bang",
    ),
    pytest.param(
        put_field("tracks", 3, "audio_file", "track_c.mp3\n"),
        3,
        "audio_file",
        id="audio-trailing-newline",
    ),
    pytest.param(
        put_field("tracks", 3, "audio_file", "track_c\x00.mp3"), 3, "audio_file", id="audio-nul"
    ),
    pytest.param(replace_line("tracks", 3, ["track_c", "Empty Room"]), 3, None, id="line-is-list"),
]


@pytest.mark.parametrize(("mutation", "line_no", "in_reason"), TRACK_LINE_ERROR_CASES)
def test_track_line_case_is_one_error_on_that_line(
    mutation: Mutation, line_no: int, in_reason: str | None
) -> None:
    """TC-5.3.6: 그 줄의 오류 하나. 다른 파일을 가리키는 오류는 없다.

    id가 중복된 곡(track_a)의 구간이나 title이 빠진 곡(track_b)의 구간에 "없는 곡을 가리킨다"는
    오류가 따라 나오지 않는다.
    """
    error = assert_single_error(validate_draft(changed(mutation)), TRACKS, line_no)

    if in_reason is not None:
        assert in_reason in error.reason, error.reason


def test_track_id_out_of_format_is_one_error_on_its_line() -> None:
    """TC-5.3.6: 1번째 줄의 id를 Track A로 바꾸면(구간 a1, a2는 track_a를 가리킨 채) tracks.jsonl의
    오류는 1번째 줄의 것 하나다. segments.jsonl을 가리키는 오류는 세지 않는다."""
    result = validate_draft(changed(put_field("tracks", 1, "id", "Track A")))

    assert [key for key in error_keys(result) if key[0] != SEGMENTS] == [(TRACKS, 1)], result.errors
    assert result.tracks is None
    assert "Track A" in errors_on(result, TRACKS, 1)[0].reason


@pytest.mark.parametrize("track_id", ["c", "track-c_1", TRACK_ID_64], ids=["c", "mixed", "64"])
def test_track_id_in_the_format_passes(track_id: str) -> None:
    """TC-5.3.6: 3번째 줄의 id를 c, track-c_1, 영소문자 64자로 바꾸면 통과한다."""
    result = validate_draft(changed(put_field("tracks", 3, "id", track_id)))

    tracks = assert_passes(result)
    assert [track.id for track in tracks] == ["track_a", "track_b", track_id]
    assert result.track_line_nos == {"track_a": 1, "track_b": 2, track_id: 3}


# docs/AI_CONTRACT.md 3.2절의 라이선스 목록. 구현의 상수를 가져오지 않고 여기에 따로 적는다. 그래야
# 구현의 목록에서 값을 빼거나 더했을 때 테스트가 빨개진다(ADR-067).
EXPECTED_LICENSES = [
    f"CC-{kind}-{version}"
    for kind in ("BY", "BY-SA", "BY-NC", "BY-NC-SA", "BY-ND", "BY-NC-ND")
    for version in ("1.0", "2.0", "2.5", "3.0", "4.0")
] + ["CC0-1.0", "CC-PDM-1.0"]
# 라이선스 목록에 없는 표기. 대소문자, 공백, 없는 버전, 유형의 이름, CC가 아닌 라이선스.
REFUSED_LICENSES = [
    "CC BY 4.0",
    "cc-by-4.0",
    "CC-BY-5.0",
    "CC-BY-4.0 ",
    " CC-BY-4.0",
    "CC-BY",
    "CC-BY-NC-SA-2.0-FR",
    "Public Domain",
    "All Rights Reserved",
    "CC0",
    "MIT",
    "아무 말",
]


def test_the_allowed_licenses_are_the_thirty_two_of_the_contract() -> None:
    """TC-5.3.18의 전제: 검증이 받는 목록이 규격의 서른두 값과 정확히 같다."""
    assert len(EXPECTED_LICENSES) == 32
    assert set(EXPECTED_LICENSES) == ALLOWED_LICENSES


@pytest.mark.parametrize("license_name", EXPECTED_LICENSES)
def test_license_in_the_allowed_list_passes_as_written(license_name: str) -> None:
    """TC-5.3.18: 2번째 줄의 license가 라이선스 목록의 값이면 통과하고 받은 값 그대로 담긴다."""
    tracks = assert_passes(validate_draft(changed(put_field("tracks", 2, "license", license_name))))

    assert track_of(tracks, "track_b").license == license_name


@pytest.mark.parametrize("license_name", REFUSED_LICENSES)
def test_license_outside_the_allowed_list_is_one_error_on_its_line(license_name: str) -> None:
    """TC-5.3.18: 라이선스 목록에 없는 license는 tracks.jsonl의 그 줄을 가리키는 오류 하나다.

    대소문자를 무시하거나 앞뒤 공백을 잘라 받으면 틀린 것이다. 통과시키면 저장에서 CHECK 제약에
    걸려 500이 된다(ADR-067).
    """
    result = validate_draft(changed(put_field("tracks", 2, "license", license_name)))

    error = assert_single_error(result, TRACKS, 2)
    assert "license" in error.reason


def test_license_outside_the_allowed_list_is_collected_with_other_errors() -> None:
    """TC-5.3.18: 다른 줄의 오류와 함께 모인다."""
    result = validate_draft(
        changed(put_field("tracks", 1, "id", "Track A"), put_field("tracks", 2, "license", "MIT"))
    )

    assert len(errors_on(result, TRACKS, 1)) >= 1
    assert len(errors_on(result, TRACKS, 2)) == 1


@pytest.mark.parametrize("duration_ms", [1, 2147483647])
def test_duration_at_the_bounds_passes(duration_ms: int) -> None:
    """TC-5.3.6: 3번째 줄의 duration_ms가 1이거나 2147483647이면 통과한다(ADR-065)."""
    tracks = assert_passes(
        validate_draft(changed(put_field("tracks", 3, "duration_ms", duration_ms)))
    )

    assert track_of(tracks, "track_c").duration_ms == duration_ms


@pytest.mark.parametrize(
    "audio_file", ["track_c.v2.ogg", "c", AUDIO_FILE_100], ids=["two-dots", "c", "100"]
)
def test_audio_file_in_the_format_passes_with_its_storage_key(audio_file: str) -> None:
    """TC-5.3.6: 3번째 줄의 audio_file이 형식에 맞으면 통과하고, 음원 키는 audio/ 뒤에 그 이름을
    붙인 값이다(ADR-062)."""
    tracks = assert_passes(
        validate_draft(changed(put_field("tracks", 3, "audio_file", audio_file)))
    )

    assert track_of(tracks, "track_c").storage_key == f"audio/{audio_file}"


def test_bundle_without_tracks_is_one_error_on_the_tracks_file() -> None:
    """TC-5.3.6: 줄이 하나도 없으면(segments.jsonl과 벡터 파일도 비움) tracks.jsonl의 line_no 없는
    오류 하나다(ADR-065)."""
    draft = changed(set_lines("tracks", []), set_lines("segments", []), clear_vectors())

    assert_single_error(validate_draft(draft), TRACKS, None)


def test_empty_title_is_accepted() -> None:
    """title은 비어 있어도 된다. 빈 문자열을 받지 않는 것은 artist, license, attribution이다
    (docs/AI_CONTRACT.md 3.2절)."""
    tracks = assert_passes(validate_draft(changed(put_field("tracks", 2, "title", ""))))

    assert track_of(tracks, "track_b").title == ""


# --- 어댑터가 읽지 못한 줄과 파일 --------------------------------------------------------


def test_tracks_file_the_adapter_could_not_read_adds_no_error() -> None:
    """어댑터가 읽지 못한 곡 파일은 "곡이 하나도 없다"는 오류를 내지 않는다. 읽기의 오류는 결과의
    errors에 넣지 않으며, 곡은 없다."""
    bundle = without_file(music_to_read_bundle(normal_music_bundle()), TRACKS)

    result = validate(bundle)

    assert result.errors == ()
    assert result.tracks is None


def test_tracks_file_whose_lines_could_not_be_read_adds_no_error() -> None:
    """어댑터가 읽지 못한 줄만 있는 곡 파일도 "곡이 하나도 없다"는 오류를 내지 않는다."""
    bundle = without_lines(music_to_read_bundle(normal_music_bundle()), TRACKS, 1, 2, 3)

    result = validate(bundle)

    assert result.errors == ()
    assert result.tracks is None


def test_track_line_the_adapter_could_not_read_leaves_other_errors_only() -> None:
    """읽지 못한 줄이 있어도 나머지 줄은 검사한다. 결과의 errors는 이 로직이 찾은 오류뿐이다."""
    bundle = without_lines(
        music_to_read_bundle(changed(put_field("tracks", 3, "duration_ms", 0))), TRACKS, 2
    )

    result = validate(bundle)

    assert_single_error(result, TRACKS, 3)


def test_tracks_file_missing_without_a_read_error_is_reported() -> None:
    """어댑터가 오류 없이 곡 파일을 빠뜨리면(약속을 어긴 묶음) 그 파일의 오류를 낸다. 오류도 곡도
    없는 결과를 돌려주지 않는다."""
    bundle = without_file(music_to_read_bundle(normal_music_bundle()), TRACKS, reported=False)

    assert_single_error(validate(bundle), TRACKS, None)


@pytest.mark.parametrize("line_no", [None, 1], ids=["whole-file", "one-line"])
def test_unread_file_named_only_by_a_key_outside_the_spec_does_not_block_the_tracks(
    line_no: int | None,
) -> None:
    """1차 리뷰 BEH-1. 책 묶음의 키(files.sentences)는 음악 묶음의 규격에 없는 무시한 필드다.
    어댑터가 그 키의 파일을 읽지 못했어도 곡들을 거부하지 않고, 응답할 읽기 오류에도 넣지 않는다."""
    draft = normal_music_bundle()
    draft.manifest["files"]["sentences"] = "notes.jsonl"
    unread = BundleError(
        file="notes.jsonl",
        reason=(
            "묶음에 이 파일이 없습니다." if line_no is None else "JSON으로 읽을 수 없는 줄입니다."
        ),
        line_no=line_no,
    )

    result = validate(music_to_read_bundle(draft, errors=[unread]))

    assert_passes(result)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="files.sentences"),)
    assert result.read_errors == ()


@pytest.mark.parametrize("key", ["sentences", "scenes"])
def test_vector_file_named_by_a_key_outside_the_spec_does_not_block_the_tracks(key: str) -> None:
    """2차 리뷰 BEH-1. 책 묶음의 키가 그 음악 묶음의 벡터 파일을 가리킨다. 어댑터는 그 이름을
    JSONL로도 읽어 오류를 내지만 벡터 파일로는 읽었다. 그 오류로 곡들을 거부하지 않는다."""
    draft = normal_music_bundle()
    draft.manifest["files"][key] = MUQ_VECTORS
    read_as_jsonl = BundleError(file=MUQ_VECTORS, reason="UTF-8로 읽을 수 없는 바이트가 있습니다.")
    bundle = music_to_read_bundle(draft, errors=[read_as_jsonl])
    assert MUQ_VECTORS in bundle.vector_files  # 전제: 벡터 파일로는 읽었다.

    result = validate(bundle)

    assert_passes(result)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field=f"files.{key}"),)
    assert result.read_errors == ()


@pytest.mark.parametrize(
    "outside_keys", [(), ("scenes",), ("sentences", "scenes")], ids=["none", "one", "two"]
)
def test_read_error_of_segments_naming_the_vector_file_is_kept_even_if_it_was_read_as_vectors(
    outside_keys: tuple[str, ...],
) -> None:
    """3차 리뷰 TST-1. 규격에 있는 JSONL 키(files.segments)가 그 묶음의 벡터 파일을 가리킨다.

    files.embeddings와 규격에 없는 키도 같은 이름을 가리키고, 그 파일은 벡터 파일로는 읽혔다.
    JSONL로 읽다 난 오류는 files.segments의 오류이기도 하므로 응답할 읽기 오류다. 이 오류를 빼면
    오류가 없는데 곡이 없는 결과가 되어 service가 500으로 끝난다.
    """
    draft = normal_music_bundle()
    draft.manifest["files"]["segments"] = MUQ_VECTORS
    for key in outside_keys:
        draft.manifest["files"][key] = MUQ_VECTORS
    read_as_jsonl = BundleError(file=MUQ_VECTORS, reason="UTF-8로 읽을 수 없는 바이트가 있습니다.")
    bundle = without_file(music_to_read_bundle(draft), SEGMENTS, reported=False)
    assert MUQ_VECTORS in bundle.vector_files  # 전제: 벡터 파일로는 읽었다.

    result = validate(dataclasses.replace(bundle, errors=[read_as_jsonl]))

    assert result.tracks is None
    assert result.read_errors == (read_as_jsonl,)


# --- TC-5.3.16 곡의 문자열 ---------------------------------------------------------------


@pytest.mark.parametrize("character", UNSTORABLE_CHARACTERS)
@pytest.mark.parametrize("field", ["title", "artist", "license", "attribution"])
def test_track_text_that_cannot_be_stored_is_one_error_on_that_field(
    field: str, character: str
) -> None:
    """TC-5.3.16: 곡의 title, artist, license, attribution에 U+0000이나 짝이 없는 서로게이트가
    있으면 그 필드를 가리키는 오류 하나다(ADR-050)."""
    draft = changed(put_field("tracks", 2, field, f"앞{character}뒤"))

    error = assert_single_error(validate_draft(draft), TRACKS, 2)

    assert field in error.reason


def test_emoji_and_hangul_in_track_text_are_kept_as_they_are() -> None:
    """TC-5.3.16: 이모지와 한글은 통과하고 글자가 그대로 담긴다. license는 라이선스 목록의 값만
    받으므로(ADR-067) 여기서 바꾸지 않는다."""
    values = {
        "title": "조용한 거리 🌙",
        "artist": "예시 아티스트 🎹",
        "attribution": "조용한 거리 — 예시 아티스트, 저작자 표시 4.0 🌙",
    }
    draft = changed(*(put_field("tracks", 1, field, value) for field, value in values.items()))

    track = track_of(assert_passes(validate_draft(draft)), "track_a")

    assert (track.title, track.artist, track.attribution) == tuple(values.values())
    assert track.license == "CC-BY-4.0"


# --- TC-5.3.7 음원 파일 이름의 경우 ------------------------------------------------------


def test_reloading_a_track_with_the_same_audio_file_passes() -> None:
    """TC-5.3.7: 이미 적재된 곡이 (track_a, audio/track_a.mp3)이면 통과한다. 같은 곡을 같은 음원으로
    다시 올린 것이다."""
    result = validate_draft(normal_music_bundle(), loaded=loaded(("track_a", "audio/track_a.mp3")))

    tracks = assert_passes(result)
    assert track_of(tracks, "track_a").storage_key == "audio/track_a.mp3"


def test_changing_the_audio_file_of_a_loaded_track_is_one_error_naming_the_old_file() -> None:
    """TC-5.3.7: 이미 적재된 곡이 (track_a, audio/track_a_old.mp3)이면 tracks.jsonl의 1번째 줄의
    오류 하나이고 reason에 기존의 파일 이름 track_a_old.mp3가 있다(ADR-061)."""
    result = validate_draft(
        normal_music_bundle(), loaded=loaded(("track_a", "audio/track_a_old.mp3"))
    )

    error = assert_single_error(result, TRACKS, 1)
    assert "track_a_old.mp3" in error.reason


def test_audio_file_of_another_loaded_track_is_one_error_naming_that_track() -> None:
    """TC-5.3.7: 이미 적재된 곡이 (other_track, audio/track_b.mp3)이면 tracks.jsonl의 2번째 줄의
    오류 하나이고 reason에 other_track이 있다(ADR-065)."""
    result = validate_draft(
        normal_music_bundle(), loaded=loaded(("other_track", "audio/track_b.mp3"))
    )

    error = assert_single_error(result, TRACKS, 2)
    assert "other_track" in error.reason


def test_two_tracks_of_the_bundle_on_one_audio_file_is_one_error_on_the_later_line() -> None:
    """TC-5.3.7: 3번째 줄의 audio_file을 track_a.mp3로 바꾸면 3번째 줄의 오류 하나이고 reason에
    track_a가 있다. 1번째 줄의 오류는 없다."""
    result = validate_draft(changed(put_field("tracks", 3, "audio_file", "track_a.mp3")))

    error = assert_single_error(result, TRACKS, 3)
    assert "track_a" in error.reason


def test_later_line_names_the_earlier_track_even_when_the_file_name_does_not() -> None:
    """앞의 곡의 ID를 reason에 담는다. 파일 이름(shared.mp3)에 곡 ID가 들어 있지 않아도 그렇다."""
    draft = changed(
        put_field("tracks", 1, "audio_file", "shared.mp3"),
        put_field("tracks", 3, "audio_file", "shared.mp3"),
    )

    error = assert_single_error(validate_draft(draft), TRACKS, 3)

    assert "track_a" in error.reason


def test_three_tracks_on_one_audio_file_are_one_error_on_each_later_line() -> None:
    """TC-5.3.7: 세 줄의 audio_file을 모두 shared.mp3로 바꾸면 2번째 줄과 3번째 줄의 오류
    하나씩이다. reason에는 앞의 곡의 ID가 있다."""
    draft = changed(
        *(put_field("tracks", line_no, "audio_file", "shared.mp3") for line_no in (1, 2, 3))
    )

    result = validate_draft(draft)

    assert sorted(error_keys(result)) == [(TRACKS, 2), (TRACKS, 3)], result.errors
    assert result.tracks is None
    [second] = errors_on(result, TRACKS, 2)
    [third] = errors_on(result, TRACKS, 3)
    assert "track_a" in second.reason
    assert "track_a" in third.reason or "track_b" in third.reason


def test_same_audio_file_out_of_format_is_only_the_format_error_on_each_line() -> None:
    """TC-5.3.7: 1번째 줄과 3번째 줄의 audio_file을 모두 형식에 맞지 않는 Bad Name.mp3로 바꾸면
    두 줄의 형식 오류 하나씩뿐이다. 같은 파일을 가리킨다는 오류는 나오지 않는다."""
    draft = changed(
        put_field("tracks", 1, "audio_file", "Bad Name.mp3"),
        put_field("tracks", 3, "audio_file", "Bad Name.mp3"),
    )

    result = validate_draft(draft)

    assert sorted(error_keys(result)) == [(TRACKS, 1), (TRACKS, 3)], result.errors
    assert result.tracks is None


def test_swapping_the_audio_files_of_two_loaded_tracks_reports_both_lines() -> None:
    """TC-5.3.7: 이미 적재된 두 곡의 audio_file을 묶음에서 서로 맞바꾸면 1번째 줄과 2번째 줄을
    가리키는 오류가 각각 하나 이상 있다."""
    draft = changed(
        put_field("tracks", 1, "audio_file", "track_b.mp3"),
        put_field("tracks", 2, "audio_file", "track_a.mp3"),
    )

    result = validate_draft(
        draft, loaded=loaded(("track_a", "audio/track_a.mp3"), ("track_b", "audio/track_b.mp3"))
    )

    assert set(error_keys(result)) == {(TRACKS, 1), (TRACKS, 2)}, result.errors
    assert result.tracks is None


def test_loaded_tracks_are_not_compared_with_an_audio_file_out_of_format() -> None:
    """형식이 틀린 audio_file로는 이미 적재된 곡과 견주지 않는다. 형식의 오류 하나만 난다."""
    draft = changed(put_field("tracks", 1, "audio_file", "Track_A.mp3"))

    error = assert_single_error(
        validate_draft(draft, loaded=loaded(("track_a", "audio/track_a.mp3"))), TRACKS, 1
    )

    assert "audio_file" in error.reason


def test_repeated_track_id_is_one_error_even_against_loaded_tracks() -> None:
    """id가 중복된 곡은 뒤의 줄에 오류 하나다. 이미 적재된 같은 ID의 곡과 음원 키가 달라도 그 오류를
    덧붙이지 않는다."""
    draft = changed(put_field("tracks", 3, "id", "track_a"))

    error = assert_single_error(
        validate_draft(draft, loaded=loaded(("track_a", "audio/track_a.mp3"))), TRACKS, 3
    )

    assert "track_a" in error.reason


def test_line_repeating_an_earlier_track_is_one_error() -> None:
    """id가 중복된 곡은 뒤의 줄에 오류 하나다. 앞의 줄을 그대로 다시 적어 audio_file까지 같아도,
    같은 파일을 가리킨다는 오류를 덧붙이지 않는다."""
    draft = normal_music_bundle()
    draft.tracks[2] = copy.deepcopy(draft.tracks[0])

    error = assert_single_error(validate_draft(draft), TRACKS, 3)

    assert "track_a" in error.reason


def test_loaded_tracks_that_the_bundle_does_not_touch_do_not_matter() -> None:
    """묶음의 곡과 ID도 음원 키도 겹치지 않는 이미 적재된 곡은 결과에 영향이 없다."""
    result = validate_draft(normal_music_bundle(), loaded=loaded(("track_z", "audio/track_z.mp3")))

    assert [track_values(track) for track in assert_passes(result)] == NORMAL_TRACK_VALUES


# --- 오류를 모두 모은다(ADR-044) ----------------------------------------------------------


def test_errors_in_the_manifest_and_two_track_lines_are_all_returned() -> None:
    """첫 오류에서 멈추지 않는다. manifest.json과 tracks.jsonl의 두 줄에 하나씩 넣은 오류가 모두
    나온다."""
    draft = changed(
        drop("created_at"),
        put_field("tracks", 1, "artist", ""),
        put_field("tracks", 3, "duration_ms", 0),
    )

    result = validate_draft(draft)

    assert Counter(error_keys(result)) == Counter([(MANIFEST, None), (TRACKS, 1), (TRACKS, 3)])
    assert result.tracks is None


def test_validation_does_not_change_its_inputs_and_repeats_the_same_result() -> None:
    """순수 함수다. 같은 입력에는 오류의 순서까지 같은 결과이고, 받은 묶음과 이미 적재된 곡을
    바꾸지 않는다."""
    bundle = music_to_read_bundle(
        changed(
            drop("created_at"),
            put_field("tracks", 1, "artist", ""),
            put_field("tracks", 3, "audio_file", "track_b.mp3"),
        )
    )
    loaded_tracks = [LoadedTrack(id="track_b", storage_key="audio/track_b_old.mp3")]
    before = copy.deepcopy((bundle, loaded_tracks))

    first = validate(bundle, loaded=loaded_tracks)
    second = validate(bundle, loaded=loaded_tracks)

    assert len(first.errors) >= 3
    assert first == second
    assert (bundle, loaded_tracks) == before


# --- TC-5.3.13 받지 않는 종류와 버전 ----------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 것). 앞의 셋이 TC-5.3.13이고, 나머지는 manifest.json으로
# 묶음의 종류나 버전을 받을 수 없는 다른 경우다.
STOPPING_CASES = [
    pytest.param(put("bundle_type", "book"), "book", id="tc-5.3.13-book"),
    pytest.param(put("bundle_type", "audio"), "audio", id="tc-5.3.13-audio"),
    pytest.param(put("schema_version_no", 2), "2", id="tc-5.3.13-version-2"),
    pytest.param(drop("bundle_type"), "bundle_type", id="bundle-type-missing"),
    pytest.param(put("bundle_type", None), "bundle_type", id="bundle-type-null"),
    pytest.param(drop("schema_version_no"), "schema_version_no", id="version-missing"),
    pytest.param(put("schema_version_no", "1"), "schema_version_no", id="version-string"),
    pytest.param(put("schema_version_no", True), "schema_version_no", id="version-true"),
    pytest.param(replace_manifest([]), None, id="manifest-list"),
]


@pytest.mark.parametrize(("mutation", "in_reason"), STOPPING_CASES)
def test_unacceptable_kind_or_version_stops_with_one_manifest_error(
    mutation: Mutation, in_reason: str | None
) -> None:
    """TC-5.3.13: manifest.json의 오류 하나만 나오고, 어긋난 줄이 있는 tracks.jsonl은 검사하지
    않는다."""
    draft = changed(
        mutation,
        put_field("tracks", 1, "artist", ""),
        drop_field("tracks", 3, "duration_ms"),
    )

    result = validate_draft(draft)

    error = assert_single_error(result, MANIFEST, None)
    assert result.stopped is True
    if in_reason is not None:
        assert in_reason in error.reason


def test_book_bundle_stops_with_one_manifest_error() -> None:
    """Epic 3의 정상 묶음(책 묶음)을 음악 검증에 넘기면 manifest.json의 오류 하나로 끝난다. 음악의
    규칙으로 검사하면 files.tracks가 없다는 오류 등이 여럿 나온다."""
    result = validate(to_read_bundle(normal_bundle()))

    error = assert_single_error(result, MANIFEST, None)
    assert result.stopped is True
    assert "book" in error.reason


# --- TC-5.3.15 받는 규격 버전 번호 ------------------------------------------------------


def test_accepted_schema_version_comes_from_the_argument() -> None:
    """TC-5.3.15: 받는 번호를 2로 넘기면 2인 묶음은 통과하고, 1인 묶음(정상 묶음)은 manifest.json의
    오류 하나이며 reason에 받은 번호 1과 받는 번호 2가 있다(ADR-049)."""
    assert_passes(validate_draft(changed(put("schema_version_no", 2)), accepted=2))

    error = assert_single_error(validate_draft(normal_music_bundle(), accepted=2), MANIFEST, None)
    assert "1" in error.reason
    assert "2" in error.reason


# --- referenced_tracks -------------------------------------------------------------------


def test_referenced_tracks_of_the_normal_bundle() -> None:
    """정상 묶음에서 곡 ID 셋과 음원 키 셋을 뽑는다. 음원 키는 audio/ 뒤에 audio_file을 붙인
    값이다."""
    referenced = referenced_tracks(music_to_read_bundle(normal_music_bundle()))

    assert sorted(referenced.track_ids) == ["track_a", "track_b", "track_c"]
    assert sorted(referenced.storage_keys) == [
        "audio/track_a.mp3",
        "audio/track_b.mp3",
        "audio/track_c.mp3",
    ]


def test_referenced_tracks_take_only_string_ids_and_audio_files() -> None:
    """id가 숫자인 줄의 id는 빠진다. 그 줄의 audio_file은 문자열이면 담는다. 문자열이 아닌
    audio_file도 빠진다."""
    draft = changed(put_field("tracks", 2, "id", 7), put_field("tracks", 3, "audio_file", 7))

    referenced = referenced_tracks(music_to_read_bundle(draft))

    assert sorted(referenced.track_ids) == ["track_a", "track_c"]
    assert sorted(referenced.storage_keys) == ["audio/track_a.mp3", "audio/track_b.mp3"]


def test_referenced_tracks_hold_each_value_once_without_checking_the_format() -> None:
    """같은 값은 한 번만 담는다. 형식은 검사하지 않으므로 형식이 틀린 값도 문자열이면 담는다."""
    draft = changed(
        put_field("tracks", 2, "id", "Track A"),
        put_field("tracks", 2, "audio_file", "Bad Name.mp3"),
        put_field("tracks", 3, "id", "track_a"),
        put_field("tracks", 3, "audio_file", "track_a.mp3"),
    )

    referenced = referenced_tracks(music_to_read_bundle(draft))

    assert Counter(referenced.track_ids) == Counter(["track_a", "Track A"])
    assert Counter(referenced.storage_keys) == Counter(["audio/track_a.mp3", "audio/Bad Name.mp3"])


def test_referenced_tracks_read_the_file_named_in_the_manifest() -> None:
    draft = changed(put("files.tracks", "songs.jsonl"))

    referenced = referenced_tracks(music_to_read_bundle(draft))

    assert sorted(referenced.track_ids) == ["track_a", "track_b", "track_c"]


def test_referenced_tracks_skip_lines_that_are_not_objects() -> None:
    draft = changed(replace_line("tracks", 2, ["track_b", "track_b.mp3"]))

    referenced = referenced_tracks(music_to_read_bundle(draft))

    assert sorted(referenced.track_ids) == ["track_a", "track_c"]
    assert sorted(referenced.storage_keys) == ["audio/track_a.mp3", "audio/track_c.mp3"]


def test_referenced_tracks_of_an_unread_tracks_file_are_empty() -> None:
    bundle = without_file(music_to_read_bundle(normal_music_bundle()), TRACKS)

    assert referenced_tracks(bundle) == ReferencedTracks(track_ids=(), storage_keys=())


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(drop("files"), id="files-missing"),
        pytest.param(put("files", []), id="files-list"),
        pytest.param(drop("files.tracks"), id="files-tracks-missing"),
        pytest.param(put("files.tracks", 7), id="files-tracks-number"),
        pytest.param(replace_manifest([]), id="manifest-list"),
        pytest.param(replace_manifest(None), id="manifest-null"),
        pytest.param(
            set_lines("tracks", [None, 7, "track_a", [], {"id": None, "audio_file": {}}]),
            id="lines-of-other-kinds",
        ),
    ],
)
def test_referenced_tracks_raise_nothing_for_unknown_shapes(mutation: Mutation) -> None:
    """어느 파일인지 알 수 없거나 줄의 모양이 다르면 빈 값이다. 예외를 던지지 않는다."""
    referenced = referenced_tracks(music_to_read_bundle(changed(mutation)))

    assert referenced == ReferencedTracks(track_ids=(), storage_keys=())


# --- 의존 방향(ADR-066) ------------------------------------------------------------------


def test_music_validation_imports_only_ports_and_the_common_module_from_app() -> None:
    """app/admin/music_validation.py가 import하는 app/의 모듈은 app/core/ports.py와 공통 모듈
    app/admin/validation_common.py뿐이다. 책 묶음 검증(app/admin/validation.py)은 import하지
    않는다(ADR-066)."""
    modules = imported_modules(MUSIC_VALIDATION_PATH.read_text(encoding="utf-8"))

    app_modules = {
        name for name in modules if name.startswith(".") or name == "app" or name.startswith("app.")
    }
    assert app_modules == {"app.core.ports", "app.admin.validation_common"}


def test_music_validation_imports_no_framework_storage_clock_or_randomness() -> None:
    """순수 함수다. 데이터베이스, 웹 프레임워크, 벡터 파일의 형식, 파일, 네트워크, 시각, 난수에 닿는
    모듈을 import하지 않는다. 벡터의 길이를 구하는 math도 공통 모듈에만 있다(ADR-066)."""
    modules = imported_modules(MUSIC_VALIDATION_PATH.read_text(encoding="utf-8"))

    top_level = {name.split(".")[0] for name in modules if not name.startswith(".")}
    forbidden = FORBIDDEN_IMPORTS | {"math", "boto3", "botocore"}
    assert top_level.isdisjoint(forbidden), top_level & forbidden


def test_music_validation_does_not_use_the_object_storage_or_the_music_store() -> None:
    """음원이 저장소에 있는지는 검증 로직이 아니라 service가 확인한다(ADR-065). 이미 적재된 곡은
    인자로만 받는다."""
    tree = ast.parse(MUSIC_VALIDATION_PATH.read_text(encoding="utf-8"))

    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert names.isdisjoint({"ObjectStorage", "ObjectStorageError", "MusicStore"}), names
