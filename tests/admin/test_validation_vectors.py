"""책 묶음을 검증하는 순수 로직의 테스트: 벡터 파일의 검사, 벡터의 정규화, 무시한 필드, 챕터 본문.

TC-3.3.1(결과의 책 전체), TC-3.3.5 ~ TC-3.3.10, 그리고 TC-3.3.12가 이 부분까지 덮는지를 옮겼다
(ADR-016, ADR-044, ADR-045). 종류와 버전, manifest.json, 문장, 장면의 구조 검사는
tests/admin/test_validation.py가 보며, 묶음을 바꾸는 도우미와 판정의 도우미도 그 파일의 것을 쓴다.

- 벡터 파일의 오류는 file이 그 벡터 파일이고 line_no가 없으며, reason에 문제가 된 장면의 ID가 있다.
- "오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다.
- 벡터는 tests/support/bundles.py의 unit_vector()로 만든다. 그 값은 32비트 실수로 반올림한 값이라
  길이가 1과 1e-6 안에서 같고, 정규화의 경계(0.001)에서 멀다.
"""

import copy
import dataclasses
import json
import math
import os
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import pytest

from app.adapters.bundle import ZipBundleReader
from app.admin.validation import BookValidation, IgnoredField, NormalizedEmbeddings
from app.core.ports import BundleError, EmbeddingModelInfo, MentionedTrack, ReadBundle
from tests.admin.test_validation import (
    MANIFEST,
    MUQ_VECTORS,
    REPO_ROOT,
    SCENES,
    SENTENCES,
    VALIDATION_PATH,
    Mutation,
    assert_passes,
    assert_single_error,
    changed,
    combine,
    drop,
    drop_field,
    error_keys,
    forbid_files_clock_and_randomness,
    imported_modules,
    put,
    put_field,
    rename_model,
    replace_line,
    scene_of,
    set_lines,
    validate,
    validate_draft,
    without_file,
    without_lines,
)
from tests.support.bundles import (
    BundleDraft,
    normal_book_to_store,
    normal_bundle,
    to_read_bundle,
    to_zip_bytes,
    unit_vector,
    vector_file_name,
)

TWO_MODELS = (("muq-mulan", 512), ("test-random", 512))
RANDOM_VECTORS = vector_file_name("test-random")
UNREAD_VECTOR_FILE = "Parquet로 읽을 수 없는 파일입니다."
# 실제 어댑터로 묶음을 읽는 테스트에서 쓰는 넉넉한 푼 크기의 상한.
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024


# --- 벡터 파일을 바꾸는 도우미 -----------------------------------------------------------

VectorEdit = Callable[[list[Any]], list[Any]]


def _row_position(draft: BundleDraft, file: str, row_id: Any) -> int:
    [position] = [n for n, (each, _) in enumerate(draft.vectors[file]) if each == row_id]
    return position


def edit_vector(scene_id: str, edit: VectorEdit, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 scene_id의 행의 값을 edit(값)으로 바꾼다."""

    def mutate(draft: BundleDraft) -> None:
        rows = draft.vectors[file]
        position = _row_position(draft, file, scene_id)
        rows[position] = (scene_id, edit(list(rows[position][1])))

    return mutate


def null_vector(scene_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 scene_id의 행의 값을 null로 바꾼다. 어댑터는 그 행을 embedding=None으로 넘긴다."""

    def mutate(draft: BundleDraft) -> None:
        rows: list[Any] = draft.vectors[file]
        rows[_row_position(draft, file, scene_id)] = (scene_id, None)

    return mutate


def set_row_id(scene_id: str, new_id: Any, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 scene_id의 행의 id를 new_id로 바꾼다."""

    def mutate(draft: BundleDraft) -> None:
        rows = draft.vectors[file]
        position = _row_position(draft, file, scene_id)
        rows[position] = (new_id, rows[position][1])

    return mutate


def remove_row(scene_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    def mutate(draft: BundleDraft) -> None:
        del draft.vectors[file][_row_position(draft, file, scene_id)]

    return mutate


def add_row(row_id: Any, values: list[Any], *, file: str = MUQ_VECTORS) -> Mutation:
    def mutate(draft: BundleDraft) -> None:
        draft.vectors[file].append((row_id, copy.deepcopy(values)))

    return mutate


def repeat_row(scene_id: str, *, file: str = MUQ_VECTORS) -> Mutation:
    """file에서 scene_id의 행을 하나 더 넣는다. 값도 같다."""

    def mutate(draft: BundleDraft) -> None:
        rows = draft.vectors[file]
        rows.append(copy.deepcopy(rows[_row_position(draft, file, scene_id)]))

    return mutate


def value_at(position: int, value: Any) -> VectorEdit:
    """값 하나를 바꾼다."""
    return lambda values: [*values[:position], value, *values[position + 1 :]]


def scaled(length: float) -> VectorEdit:
    """길이가 1인 벡터를 길이가 length가 되게 늘인다. 방향은 그대로다."""
    return lambda values: [value * length for value in values]


def length_of(values: Sequence[float]) -> float:
    return math.sqrt(math.fsum(value * value for value in values))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b, strict=True)) / (length_of(a) * length_of(b))


def without_vector_file(bundle: ReadBundle, file: str, *, reported: bool = True) -> ReadBundle:
    """어댑터가 벡터 파일 file을 읽지 못한 묶음. vector_files에 그 키가 없다.

    reported이면 errors에 그 파일의 오류가 있다(어댑터의 약속). 아니면 약속을 어긴 묶음이다.
    """
    return dataclasses.replace(
        bundle,
        vector_files={name: rows for name, rows in bundle.vector_files.items() if name != file},
        errors=[*bundle.errors, BundleError(file=file, reason=UNREAD_VECTOR_FILE)]
        if reported
        else list(bundle.errors),
    )


# --- TC-3.3.1 정상 묶음의 결과 -----------------------------------------------------------


@pytest.mark.parametrize(
    "models",
    [
        pytest.param((("muq-mulan", 512),), id="one-model"),
        pytest.param(TWO_MODELS, id="two-models"),
    ],
)
def test_normal_bundle_becomes_exactly_the_expected_book(
    models: tuple[tuple[str, int], ...],
) -> None:
    """TC-3.3.1: 오류, 무시한 필드, 정규화한 벡터가 모두 없다.

    결과의 책은 normal_book_to_store()와 같다. 책 정보, 챕터의 범위와 본문(문단), 장면, 장면마다
    모델별 벡터가 모두 들어 있으며, 벡터는 묶음의 값 그대로다.
    """
    draft = normal_bundle(models=models)

    result = validate_draft(draft)

    book = assert_passes(result)
    assert result.ignored_fields == ()
    assert result.normalized_embeddings == ()
    assert book == normal_book_to_store(models=models)
    for name, _ in models:
        received = dict(draft.vectors[vector_file_name(name)])
        for scene in book.scenes:
            assert list(scene.embeddings[name]) == received[scene.external_id]


def test_integer_values_are_accepted_as_real_numbers() -> None:
    """정수는 실수로 받는다. bool만 실수로 받지 않는다."""
    integers = [1] + [0] * 511

    book = assert_passes(validate_draft(changed(edit_vector("s2", lambda _: integers))))

    assert list(scene_of(book, "s2").embeddings["muq-mulan"]) == integers


# --- TC-3.3.5 벡터 파일의 경우 -----------------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 장면의 ID). 표의 행을 모두 옮겼다. 한 칸에 /로 나뉜 경우와
# "true나 문자열"은 각각 한 케이스다. 마지막 행(모델 두 개)은 아래의 따로 된 테스트다.
VECTOR_FILE_CASES = [
    pytest.param(edit_vector("s2", lambda values: values[:511]), "s2", id="511-values"),
    pytest.param(edit_vector("s2", lambda values: [*values, 0.0]), "s2", id="513-values"),
    pytest.param(edit_vector("s2", value_at(7, math.nan)), "s2", id="nan"),
    pytest.param(edit_vector("s2", value_at(7, math.inf)), "s2", id="positive-infinity"),
    pytest.param(edit_vector("s2", value_at(7, -math.inf)), "s2", id="negative-infinity"),
    pytest.param(edit_vector("s2", lambda values: [0.0] * len(values)), "s2", id="all-zero"),
    pytest.param(remove_row("s2"), "s2", id="row-missing"),
    pytest.param(add_row("ghost", unit_vector(512, seed=99)), "ghost", id="ghost-row"),
    pytest.param(repeat_row("s2"), "s2", id="row-twice"),
    pytest.param(edit_vector("s2", value_at(7, True)), "s2", id="true-among-values"),
    pytest.param(edit_vector("s2", value_at(7, "0.1")), "s2", id="string-among-values"),
    # Parquet에서 embedding이 null인 행. 어댑터가 embedding=None으로 넘긴다(1차 리뷰 COR-3).
    pytest.param(null_vector("s2"), "s2", id="null-row"),
]


@pytest.mark.parametrize(("mutation", "scene_id"), VECTOR_FILE_CASES)
def test_vector_file_case_is_one_error_naming_the_scene(mutation: Mutation, scene_id: str) -> None:
    """TC-3.3.5: 벡터 파일의 오류 하나이고 reason에 그 장면의 ID가 있다. 정규화한 수에 세지 않는다.

    한 벡터에 NaN이 여럿이어도 오류는 하나다(nan-twice 케이스는 아래에 따로 있다).
    """
    result = validate_draft(changed(mutation))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert scene_id in error.reason, error.reason
    assert result.normalized_embeddings == ()


def test_null_and_nan_rows_of_a_real_parquet_are_one_error_each() -> None:
    """embedding이 null인 행과 NaN이 든 행이 함께 있는 실제 Parquet를 어댑터부터 검증까지 흘린다.

    2차 리뷰 TST-1. 두 장면의 오류가 하나씩, 모두 둘이다. null 행을 건너뛰면 s2에 벡터가 없는 책이
    통과하고, None을 목록처럼 다루면 TypeError로 500이 된다. null 행 하나가 같은 파일의 다른 오류를
    가리지도 않는다.
    """
    draft = changed(null_vector("s2"), edit_vector("s3", value_at(7, math.nan)))
    bundle = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES).read(
        to_zip_bytes(draft)
    )
    # 전제: 어댑터는 파일을 읽었고 null 행을 None으로 넘겼다.
    assert bundle.errors == []
    assert [row.embedding is None for row in bundle.vector_files[MUQ_VECTORS]] == [
        False,
        True,
        False,
    ]

    result = validate(bundle)

    assert error_keys(result) == [(MUQ_VECTORS, None), (MUQ_VECTORS, None)]
    named = [
        scene_id
        for error in result.errors
        for scene_id in ("s1", "s2", "s3")
        if f'"{scene_id}"' in error.reason
    ]
    assert sorted(named) == ["s2", "s3"]
    assert result.book is None


def test_vector_with_several_nans_is_one_error() -> None:
    """문제가 있는 벡터 하나에 오류 하나다."""
    draft = changed(edit_vector("s2", lambda values: [math.nan, math.inf, *values[2:-1], math.nan]))

    error = assert_single_error(validate_draft(draft), MUQ_VECTORS, None)
    assert "s2" in error.reason


def test_second_model_file_is_checked_too() -> None:
    """TC-3.3.5의 마지막 행: 모델 두 개를 담은 묶음에서 둘째 모델의 파일에만 s3의 행이 없으면, 둘째
    모델의 파일을 가리키는 오류 하나다. 첫 모델의 파일만 검사하면 실패한다."""
    draft = normal_bundle(models=TWO_MODELS)
    remove_row("s3", file=RANDOM_VECTORS)(draft)

    error = assert_single_error(validate_draft(draft), RANDOM_VECTORS, None)
    assert "s3" in error.reason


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
    """NaN, 무한대, 길이 0인 벡터는 오류이고 정규화한 수에 세지 않는다.

    같은 파일에 길이가 2인 벡터를 하나 두어, 오류가 있어도 정규화한 수는 센다는 것과 그 수가 1이라는
    것을 함께 본다. 오류가 있으면 아무것도 세지 않는 구현도 "세지 않는다"를 지키는 것처럼 보이기
    때문이다.
    """
    result = validate_draft(changed(edit_vector("s1", scaled(2.0)), edit_vector("s2", broken)))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "s2" in error.reason
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=MUQ_VECTORS, count=1),)


# --- TC-3.3.6 다섯 곳의 오류 -------------------------------------------------------------


def test_five_changes_are_exactly_five_errors() -> None:
    """TC-3.3.6의 앞의 경우: 다섯 곳을 한꺼번에 바꾸면 오류가 정확히 다섯 개다.

    각각의 file과 line_no가 바꾼 곳과 같다. 첫 오류에서 멈추거나 따라 나오는 오류를 만들면 실패한다.
    """
    result = validate_draft(
        changed(
            put("book.id", "Sample"),
            drop_field("sentences", 4, "text"),
            put_field("scenes", 1, "valence", 1.5),
            put_field("scenes", 3, "end_sentence_idx", 10),
            edit_vector("s2", value_at(0, math.nan)),
        )
    )

    assert len(result.errors) == 5, result.errors
    assert Counter(error_keys(result)) == Counter(
        [(MANIFEST, None), (SENTENCES, 4), (SCENES, 1), (SCENES, 3), (MUQ_VECTORS, None)]
    )
    [vector_error] = [error for error in result.errors if error.file == MUQ_VECTORS]
    assert "s2" in vector_error.reason
    assert result.book is None


# --- TC-3.3.7 규격에 없는 필드 -----------------------------------------------------------

# 규격에 없는 필드에 넣는 값. 결과의 책 어디에도 나오면 안 된다.
IGNORED_MARK = "IGNORED-VALUE"
IGNORED_NUMBER = 0.4321


def bundle_with_unknown_fields() -> BundleDraft:
    """TC-3.3.7의 묶음. 규격에 없는 필드를 여러 파일, 여러 줄, 여러 항목에 더했다."""
    return changed(
        put("note", f"{IGNORED_MARK}-note"),
        put("book.subtitle", f"{IGNORED_MARK}-subtitle"),
        put("book.chapters.0.page", f"{IGNORED_MARK}-page-1"),
        put("book.chapters.1.page", f"{IGNORED_MARK}-page-2"),
        put("embedding_models.0.revision", f"{IGNORED_MARK}-revision"),
        put_field("sentences", 1, "speaker", f"{IGNORED_MARK}-speaker-1"),
        put_field("sentences", 5, "speaker", f"{IGNORED_MARK}-speaker-5"),
        put_field("sentences", 9, "speaker", f"{IGNORED_MARK}-speaker-9"),
        put_field("scenes", 1, "literary_tags", [f"{IGNORED_MARK}-tag-1"]),
        put_field("scenes", 3, "literary_tags", [f"{IGNORED_MARK}-tag-3"]),
        put_field("scenes", 2, "valance", IGNORED_NUMBER),
        put_field(
            "scenes",
            2,
            "mentioned_tracks",
            [
                {"title": "Michelle", "artist": "The Beatles", "composer": f"{IGNORED_MARK}-c1"},
                {"title": "Yesterday", "composer": f"{IGNORED_MARK}-c2"},
            ],
        ),
    )


def leaves(value: object) -> Iterator[object]:
    """값 안의 모든 잎(문자열, 수, None)과 매핑의 키. 데이터클래스, 매핑, 목록을 펼친다."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        for field in dataclasses.fields(value):
            yield from leaves(getattr(value, field.name))
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield key
            yield from leaves(item)
    elif isinstance(value, str | bytes):
        yield value
    elif isinstance(value, Sequence):
        for item in value:
            yield from leaves(item)
    else:
        yield value


def test_unknown_fields_are_ignored_once_per_file_and_field() -> None:
    """TC-3.3.7: 오류가 없고, 무시한 필드는 정확히 여덟 개이며 겹치는 항목이 없다.

    목록의 항목에 든 필드는 인덱스 없이 적고, 같은 필드가 여러 줄이나 여러 항목에 있어도 한 번만
    담는다. 이름을 잘못 적은 선택 필드(valance)도 무시한 필드다. 결과의 책에는 이 필드들의 값과
    이름이 어디에도 없다.
    """
    result = validate_draft(bundle_with_unknown_fields())

    book = assert_passes(result)
    assert len(result.ignored_fields) == 8, result.ignored_fields
    assert set(result.ignored_fields) == {
        IgnoredField(file=MANIFEST, field="note"),
        IgnoredField(file=MANIFEST, field="book.subtitle"),
        IgnoredField(file=MANIFEST, field="book.chapters.page"),
        IgnoredField(file=MANIFEST, field="embedding_models.revision"),
        IgnoredField(file=SENTENCES, field="speaker"),
        IgnoredField(file=SCENES, field="literary_tags"),
        IgnoredField(file=SCENES, field="valance"),
        IgnoredField(file=SCENES, field="mentioned_tracks.composer"),
    }
    found = list(leaves(book))
    assert not [leaf for leaf in found if isinstance(leaf, str) and IGNORED_MARK in leaf]
    unknown_names = {"note", "subtitle", "page", "revision", "speaker", "literary_tags"}
    assert unknown_names.isdisjoint(leaf for leaf in found if isinstance(leaf, str))
    assert {"valance", "composer"}.isdisjoint(leaf for leaf in found if isinstance(leaf, str))
    assert IGNORED_NUMBER not in [leaf for leaf in found if isinstance(leaf, float)]
    assert scene_of(book, "s2").valence is None
    # 무시한 필드가 있어도 받은 필드는 그대로 담긴다.
    expected = normal_book_to_store()
    tracks = (MentionedTrack("Michelle", "The Beatles"), MentionedTrack("Yesterday", None))
    assert book == dataclasses.replace(
        expected,
        scenes=tuple(
            dataclasses.replace(scene, mentioned_tracks=tracks)
            if scene.external_id == "s2"
            else scene
            for scene in expected.scenes
        ),
    )


def test_unknown_fields_are_collected_even_when_there_are_errors() -> None:
    """무시한 필드는 오류가 아니다. 다른 오류가 있어도 모으며, 오류로 올리지 않는다."""
    draft = bundle_with_unknown_fields()
    put_field("scenes", 1, "valence", 1.5)(draft)

    result = validate_draft(draft)

    assert error_keys(result) == [(SCENES, 1)], result.errors
    assert len(result.ignored_fields) == 8


# --- TC-3.3.8 정규화의 경계 --------------------------------------------------------------

TEST_MODEL = EmbeddingModelInfo(name="test-model", dim=4)
TEST_MODEL_VECTORS = vector_file_name("test-model")


def bundle_with_vectors(vectors: Sequence[list[float]]) -> BundleDraft:
    """test-model(4차원) 하나로 장면마다 vectors의 벡터를 담은 묶음. 장면은 문장 하나씩이다.

    장면의 ID는 t0, t1, ...이고, n번째 장면은 문장 n이다. 장면은 열 개까지 만들 수 있다.
    """
    draft = normal_bundle(models=(("test-model", 4),))
    draft.scenes[:] = [
        {
            "id": f"t{n}",
            "start_sentence_idx": n,
            "end_sentence_idx": n,
            "caption": "calm piano",
            "mentioned_tracks": [],
        }
        for n in range(len(vectors))
    ]
    draft.vectors = {
        TEST_MODEL_VECTORS: [(f"t{n}", list(values)) for n, values in enumerate(vectors)]
    }
    return draft


def validate_with_test_model(draft: BundleDraft) -> BookValidation:
    return validate(to_read_bundle(draft), models=(TEST_MODEL,))


def test_only_vectors_off_by_more_than_the_tolerance_are_normalized() -> None:
    """TC-3.3.8: 길이가 1.0, 1.0009, 0.9991, 1.0011, 0.9989, 2.0인 벡터 여섯 개.

    오류가 없고, normalized_embeddings는 그 벡터 파일 하나이며 count가 3이다. 앞의 셋은 받은 값과
    똑같고(다시 나누지 않음), 뒤의 셋은 길이가 1과 1e-6 안에서 같고 방향이 받은 벡터와 같다.
    경계를 0.01이나 0.0001로 두거나, 길이가 맞는 벡터까지 다시 나누거나, 수를 세지 않으면 실패한다.
    """
    lengths = (1.0, 1.0009, 0.9991, 1.0011, 0.9989, 2.0)
    received = [scaled(length)(unit_vector(4, seed=n)) for n, length in enumerate(lengths)]

    result = validate_with_test_model(bundle_with_vectors(received))

    book = assert_passes(result)
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=TEST_MODEL_VECTORS, count=3),)
    stored = [list(scene_of(book, f"t{n}").embeddings["test-model"]) for n in range(6)]
    for n in range(3):
        assert stored[n] == received[n], f"길이 {lengths[n]}인 벡터를 다시 나눴다"
    for n in range(3, 6):
        assert abs(length_of(stored[n]) - 1.0) <= 1e-6, (lengths[n], length_of(stored[n]))
        assert math.isclose(cosine(stored[n], received[n]), 1.0, abs_tol=1e-12)
        assert stored[n] != received[n]


def test_tolerance_is_judged_on_the_length_of_the_received_values() -> None:
    """경계는 받은 값의 실제 길이로 판정한다. 1에서 0.001 이하로 벗어나면 그대로 둔다.

    실수 1.001은 1에서 0.001보다 조금 덜 벗어난다(1.000999999999999889…). 그래서 그대로 두며,
    `길이 >= 1.001`처럼 경계를 포함해 견주면 실패한다. 그 바로 다음 실수는 0.001을 넘게 벗어나므로
    나눈다. 1보다 작은 쪽도 같다. 실수 0.999 자체는 1에서 0.001보다 조금 더 벗어나 쓰지 않았다.
    """
    kept_above = [1.001, 0.0, 0.0, 0.0]
    normalized_above = [math.nextafter(1.001, 2.0), 0.0, 0.0, 0.0]
    kept_below = [0.0, math.nextafter(0.999, 1.0), 0.0, 0.0]
    normalized_below = [0.0, 0.0, math.nextafter(0.999, 0.0), 0.0]

    result = validate_with_test_model(
        bundle_with_vectors([kept_above, normalized_above, kept_below, normalized_below])
    )

    book = assert_passes(result)
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=TEST_MODEL_VECTORS, count=2),)
    stored = [list(scene_of(book, f"t{n}").embeddings["test-model"]) for n in range(4)]
    assert stored[0] == kept_above
    assert stored[1] == [1.0, 0.0, 0.0, 0.0]
    assert stored[2] == kept_below
    assert stored[3] == [0.0, 0.0, 1.0, 0.0]


@pytest.mark.parametrize(
    "values",
    [
        pytest.param([1e300, 1e300, -1e300, 1e300], id="huge"),
        pytest.param([1e-300, 0.0, 2e-300, 0.0], id="tiny"),
        pytest.param([5e-324, 0.0, 0.0, 0.0], id="smallest-subnormal"),
    ],
)
def test_vectors_far_from_unit_length_are_still_normalized(values: list[float]) -> None:
    """제곱하면 넘치거나 0이 되는 값이라도, 길이가 0이 아니면 정규화한다."""
    result = validate_with_test_model(bundle_with_vectors([values]))

    book = assert_passes(result)
    stored = list(scene_of(book, "t0").embeddings["test-model"])
    assert all(math.isfinite(value) for value in stored)
    assert abs(length_of(stored) - 1.0) <= 1e-6
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=TEST_MODEL_VECTORS, count=1),)


def test_normalization_does_not_round_to_32_bit() -> None:
    """정규화한 값을 32비트 실수로 반올림하지 않는다. 저장할 때 데이터베이스가 한다."""
    values = [0.1, 0.2, 0.3, 0.4]  # 길이 0.5477…

    book = assert_passes(validate_with_test_model(bundle_with_vectors([values])))

    stored = list(scene_of(book, "t0").embeddings["test-model"])
    norm = math.sqrt(0.3)
    for got, value in zip(stored, values, strict=True):
        assert math.isclose(got, value / norm, rel_tol=1e-12)


# --- TC-3.3.9 파일별로 센다 --------------------------------------------------------------


def test_normalized_vectors_are_counted_per_file() -> None:
    """TC-3.3.9: test-random 파일의 벡터 둘만 길이가 2이면, 그 파일의 항목 하나만 있고 count가 2다.

    정규화한 벡터가 없는 muq-mulan 파일을 count 0으로 담으면 실패한다.
    """
    draft = normal_bundle(models=TWO_MODELS)
    edit_vector("s1", scaled(2.0), file=RANDOM_VECTORS)(draft)
    edit_vector("s3", scaled(2.0), file=RANDOM_VECTORS)(draft)

    result = validate_draft(draft)

    book = assert_passes(result)
    assert result.normalized_embeddings == (NormalizedEmbeddings(file=RANDOM_VECTORS, count=2),)
    received = dict(normal_bundle(models=TWO_MODELS).vectors[RANDOM_VECTORS])
    for scene in book.scenes:
        stored = list(scene.embeddings["test-random"])
        assert abs(length_of(stored) - 1.0) <= 1e-6
        assert math.isclose(cosine(stored, received[scene.external_id]), 1.0, abs_tol=1e-12)
    assert list(scene_of(book, "s2").embeddings["test-random"]) == received["s2"]


def test_normal_bundle_has_no_normalized_vectors() -> None:
    """TC-3.3.9: 정상 묶음은 빈 목록이다."""
    assert validate_draft(normal_bundle(models=TWO_MODELS)).normalized_embeddings == ()


# --- TC-3.3.10 챕터의 본문 ---------------------------------------------------------------


def expected_content(draft: BundleDraft, paragraphs: list[list[int]]) -> dict[str, Any]:
    """문장 인덱스의 묶음으로 docs/API.md 4.6절의 paragraphs 모양을 만든다."""
    texts = {line["idx"]: line["text"] for line in draft.sentences}
    return {
        "paragraphs": [
            {"paragraph_idx": n, "sentences": [{"idx": idx, "text": texts[idx]} for idx in idxs]}
            for n, idxs in enumerate(paragraphs)
        ]
    }


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(combine(), id="normal"),
        pytest.param(
            put_field("sentences", 7, "is_paragraph_start", False), id="idx-6-not-paragraph-start"
        ),
        pytest.param(
            put_field("sentences", 1, "is_paragraph_start", False), id="idx-0-not-paragraph-start"
        ),
    ],
)
def test_chapter_content_is_grouped_into_paragraphs_per_chapter(mutation: Mutation) -> None:
    """TC-3.3.10: 1챕터는 문장 0~5에 문단 둘(0~2, 3~5), 2챕터는 문장 6~9에 문단 둘(6~7, 8~9)이다.

    paragraph_idx는 챕터마다 0부터 세고, 문장마다 idx와 text만 있다. 챕터의 첫 문장은
    is_paragraph_start가 false여도 문단의 시작이다. 문단을 책 전체에서 이어 세거나, 챕터의 첫
    문장을 앞 챕터의 문단에 붙이면 실패한다.
    """
    draft = changed(mutation)

    book = assert_passes(validate_draft(draft))

    [first, second] = book.chapters
    assert (first.first_sentence_idx, first.last_sentence_idx) == (0, 5)
    assert (second.first_sentence_idx, second.last_sentence_idx) == (6, 9)
    assert first.content == expected_content(draft, [[0, 1, 2], [3, 4, 5]])
    assert second.content == expected_content(draft, [[6, 7], [8, 9]])


def test_one_sentence_chapter_is_one_paragraph() -> None:
    """2챕터가 문장 9 하나이면 1챕터는 문장 0~8이고 문단은 0, 3, 6, 8에서 시작한다."""
    draft = changed(put("book.chapters.1.first_sentence_idx", 9))

    book = assert_passes(validate_draft(draft))

    assert book.chapters[0].content == expected_content(draft, [[0, 1, 2], [3, 4, 5], [6, 7], [8]])
    assert book.chapters[1].content == expected_content(draft, [[9]])


# --- 따라 나오는 오류를 만들지 않는다 ---------------------------------------------------


@pytest.mark.parametrize(
    ("mutation", "line_no"),
    [
        pytest.param(drop_field("scenes", 2, "caption"), 2, id="caption-missing"),
        pytest.param(put_field("scenes", 2, "caption", 7), 2, id="caption-number"),
        pytest.param(put_field("scenes", 2, "mentioned_tracks", None), 2, id="mentioned-null"),
        pytest.param(put_field("scenes", 3, "end_sentence_idx", 10), 3, id="end-beyond-last"),
        pytest.param(put_field("scenes", 2, "end_sentence_idx", 3), 2, id="end-before-start"),
    ],
)
def test_scene_line_with_a_readable_id_keeps_its_vector(mutation: Mutation, line_no: int) -> None:
    """장면의 줄에 다른 오류가 있어도 id를 읽을 수 있으면, 그 장면의 벡터를 "없는 장면을
    가리킨다"고 하지 않는다. 오류는 그 줄의 것 하나다."""
    assert_single_error(validate_draft(changed(mutation)), SCENES, line_no)


def test_vectors_of_a_scene_with_other_errors_are_still_checked() -> None:
    """id를 읽을 수 있는 장면이면 다른 오류가 있어도 그 장면의 벡터가 있는지와 값을 검사한다."""
    result = validate_draft(
        changed(
            drop_field("scenes", 2, "caption"),
            remove_row("s2"),
            put_field("scenes", 3, "valence", 1.5),
            edit_vector("s3", value_at(0, math.nan)),
        )
    )

    assert Counter(error_keys(result)) == Counter(
        [(SCENES, 2), (SCENES, 3), (MUQ_VECTORS, None), (MUQ_VECTORS, None)]
    )
    vector_reasons = [error.reason for error in result.errors if error.file == MUQ_VECTORS]
    assert any("s2" in reason for reason in vector_reasons), vector_reasons
    assert any("s3" in reason for reason in vector_reasons), vector_reasons


def changed_from(draft: BundleDraft, *mutations: Mutation) -> BundleDraft:
    """draft의 복사본에 mutations를 적용한다."""
    copied = copy.deepcopy(draft)
    for mutate in mutations:
        mutate(copied)
    return copied


S3_VECTOR_MISSING = (MUQ_VECTORS, None)

# 장면의 ID를 다 알 수 없는 경우. (읽은 묶음을 만드는 함수, 기대하는 오류의 (file, line_no)).
# 어느 경우든 벡터 파일에 없는 장면(ghost)의 행을 더하고 s3의 행을 뺀다. ghost의 행은 오류가 아니다.
# s3의 줄을 읽었으면 s3의 벡터가 없다는 오류 하나가 나온다(S3_VECTOR_MISSING).
UNKNOWN_SCENE_ID_CASES = [
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, drop_field("scenes", 2, "id"))),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="id-missing",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, put_field("scenes", 2, "id", 7))),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="id-number",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, put_field("scenes", 2, "id", "s2\u0000"))),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="id-nul",
    ),
    pytest.param(
        lambda draft: to_read_bundle(
            changed_from(
                draft, put_field("scenes", 2, "id", "s2\u0000"), set_row_id("s2", "s2\u0000")
            )
        ),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="id-nul-in-both",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, put_field("scenes", 2, "id", "s2\ud800"))),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="id-surrogate",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, replace_line("scenes", 2, ["s2"]))),
        [(SCENES, 2), S3_VECTOR_MISSING],
        id="line-is-list",
    ),
    pytest.param(
        lambda draft: without_lines(to_read_bundle(draft), SCENES, 2),
        [S3_VECTOR_MISSING],
        id="line-unread-by-adapter",
    ),
    pytest.param(
        lambda draft: without_file(to_read_bundle(draft), SCENES),
        [],
        id="file-unread-by-adapter",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, put("files.scenes", 7))),
        [(MANIFEST, None)],
        id="file-name-unknown",
    ),
    pytest.param(
        lambda draft: to_read_bundle(changed_from(draft, set_lines("scenes", []))),
        [(SCENES, None)],
        id="no-scenes",
    ),
]


@pytest.mark.parametrize(("make_bundle", "expected"), UNKNOWN_SCENE_ID_CASES)
def test_unknown_scene_ids_skip_only_the_check_for_rows_of_missing_scenes(
    make_bundle: Callable[[BundleDraft], ReadBundle], expected: list[tuple[str, int | None]]
) -> None:
    """장면의 ID를 다 알 수 없으면 "없는 장면을 가리킨다"를 견주지 않는다. 하지만 ID를 읽은 장면에
    벡터가 없다는 것은 다른 줄의 ID와 관계없이 판정할 수 있으므로 낸다(3차 리뷰 COR-2).

    id를 읽을 수 없거나 저장할 수 없는 줄, 어댑터가 읽지 못한 줄, 읽지 못한 장면 파일, 어느
    파일인지 알 수 없는 장면 파일, 장면이 하나도 없는 파일이 여기에 해당한다. 오류를 모두 모아 한
    번에 응답하므로(E3 "못 박을 것"), ID를 고쳐 다시 올린 뒤에야 빠진 벡터를 알게 되면 안 된다.
    """
    draft = changed(add_row("ghost", unit_vector(512, seed=99)), remove_row("s3"))

    result = validate(make_bundle(draft))

    assert error_keys(result) == expected, result.errors
    assert result.book is None
    vector_reasons = [error.reason for error in result.errors if error.file == MUQ_VECTORS]
    assert all("s3" in reason and "ghost" not in reason for reason in vector_reasons), (
        vector_reasons
    )


def test_values_are_checked_even_when_scene_ids_are_unknown() -> None:
    """견주지 않는 것은 장면의 참조뿐이다. 벡터의 값은 장면의 ID를 몰라도 검사한다."""
    draft = changed(edit_vector("s2", value_at(0, math.nan)))

    result = validate(without_file(to_read_bundle(draft), SCENES))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "s2" in error.reason


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(combine(), id="vectors-as-they-are"),
        pytest.param(repeat_row("s1"), id="repeated-id-row-twice"),
    ],
)
def test_repeated_scene_id_adds_no_vector_error(mutation: Mutation) -> None:
    """2번째 줄의 id가 s1과 겹치면 s2의 행은 갈 곳이 없지만, 그 때문에 벡터 파일의 오류를 내지
    않는다. 겹친 ID의 행이 두 번 있는 것도 오류로 내지 않는다."""
    result = validate_draft(changed(put_field("scenes", 2, "id", "s1"), mutation))

    assert error_keys(result) == [(SCENES, 2)], result.errors


def test_repeated_scene_id_still_checks_that_other_scenes_have_vectors() -> None:
    result = validate_draft(changed(put_field("scenes", 2, "id", "s1"), remove_row("s3")))

    assert Counter(error_keys(result)) == Counter([(SCENES, 2), (MUQ_VECTORS, None)])
    [vector_error] = [error for error in result.errors if error.file == MUQ_VECTORS]
    assert "s3" in vector_error.reason


def test_vector_file_the_adapter_could_not_read_adds_no_error() -> None:
    """어댑터가 읽지 못한 벡터 파일은 검사하지 않는다. 어댑터가 이미 그 파일의 오류를 올렸다."""
    result = validate(without_vector_file(to_read_bundle(normal_bundle()), MUQ_VECTORS))

    assert result.errors == ()
    assert result.book is None


def test_vector_file_missing_without_a_read_error_is_reported() -> None:
    """어댑터가 약속과 달리 오류 없이 벡터 파일을 빠뜨리면 그 파일의 오류 하나를 낸다.

    벡터가 없는 장면을 담은 책을 오류 없이 돌려주지 않기 위해서다.
    """
    bundle = without_vector_file(to_read_bundle(normal_bundle()), MUQ_VECTORS, reported=False)

    assert_single_error(validate(bundle), MUQ_VECTORS, None)


def test_only_the_second_models_unread_file_is_skipped() -> None:
    draft = normal_bundle(models=TWO_MODELS)
    edit_vector("s2", value_at(0, math.nan))(draft)

    result = validate(without_vector_file(to_read_bundle(draft), RANDOM_VECTORS))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "s2" in error.reason


@pytest.mark.parametrize(
    "model_change",
    [
        pytest.param(rename_model("muq-mulan", "MuQ-MuLan"), id="unregistered-name"),
        pytest.param(put("embedding_models.0.dim", 256), id="dim-differs-from-registered"),
        pytest.param(put("embedding_models.0.dim", "512"), id="dim-unreadable"),
    ],
)
@pytest.mark.parametrize(
    "vector_change",
    [
        pytest.param(edit_vector("s2", lambda values: values[:511]), id="one-vector-511"),
        pytest.param(edit_vector("s2", lambda values: values[:256]), id="one-vector-256"),
        pytest.param(combine(), id="all-vectors-512"),
    ],
)
def test_model_with_a_manifest_error_skips_the_dimension_check(
    model_change: Mutation, vector_change: Mutation
) -> None:
    """모델이 등록되지 않았거나 차원이 등록된 값과 달라(또는 읽을 수 없어) manifest.json의 오류가
    난 모델은 그 벡터 파일의 값의 수를 견주지 않는다. 오류는 manifest.json의 것뿐이다."""
    result = validate_draft(changed(model_change, vector_change))

    assert result.errors, "오류가 하나도 없다"
    assert all(key == (MANIFEST, None) for key in error_keys(result)), result.errors


def test_model_with_a_manifest_error_still_has_its_values_checked() -> None:
    """견주지 않는 것은 차원뿐이다. 등록되지 않은 이름의 벡터 파일도 NaN은 오류다."""
    result = validate_draft(
        changed(rename_model("muq-mulan", "MuQ-MuLan"), edit_vector("s2", value_at(0, math.nan)))
    )

    assert Counter(error_keys(result)) == Counter([(MANIFEST, None), (MUQ_VECTORS, None)])


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(put("embedding_models", []), id="empty"),
        pytest.param(drop("embedding_models"), id="missing"),
    ],
)
def test_no_embedding_models_is_one_manifest_error(mutation: Mutation) -> None:
    """embedding_models가 빈 목록이거나 없으면 manifest.json의 오류 하나다. "장면에 벡터가 없다"는
    오류를 장면마다 내지 않는다."""
    error = assert_single_error(validate_draft(changed(mutation)), MANIFEST, None)

    assert "embedding_models" in error.reason


@pytest.mark.parametrize("row_id", [pytest.param(7, id="number"), pytest.param(None, id="null")])
def test_row_id_that_is_not_a_string_is_one_error(row_id: Any) -> None:
    """행의 id가 문자열이 아니면 그 파일의 오류 하나다. 그 행이 어느 장면의 것인지 알 수 없으므로
    "장면 s2에 벡터가 없다"는 오류를 따라 내지 않는다."""
    result = validate_draft(changed(set_row_id("s2", row_id)))

    error = assert_single_error(result, MUQ_VECTORS, None)
    assert "id" in error.reason


# --- TC-3.3.12 순수 함수 -----------------------------------------------------------------


def bundle_with_vector_trouble() -> BundleDraft:
    """벡터 파일 둘에 오류와 정규화가 함께 있고, 무시한 필드도 여러 곳에 있는 묶음."""
    draft = normal_bundle(models=TWO_MODELS)
    combine(
        put("note", "a"),
        put("book.subtitle", "b"),
        put("embedding_models.1.revision", 2),
        put_field("sentences", 2, "speaker", "c"),
        put_field("scenes", 1, "zeta", 1),
        put_field("scenes", 1, "alpha", 2),
        put_field("scenes", 3, "literary_tags", ["d"]),
        edit_vector("s1", scaled(2.0)),
        edit_vector("s3", scaled(3.0)),
        add_row("ghost-b", unit_vector(512, seed=7)),
        add_row("ghost-a", unit_vector(512, seed=8)),
        edit_vector("s2", value_at(3, math.nan), file=RANDOM_VECTORS),
        edit_vector("s3", lambda values: values[:100], file=RANDOM_VECTORS),
        edit_vector("s1", scaled(0.5), file=RANDOM_VECTORS),
    )(draft)
    return draft


def bundle_with_normalization() -> BundleDraft:
    """오류 없이 정규화만 있는 묶음(TC-3.3.9의 앞의 경우)."""
    draft = normal_bundle(models=TWO_MODELS)
    edit_vector("s1", scaled(2.0), file=RANDOM_VECTORS)(draft)
    edit_vector("s3", scaled(2.0), file=RANDOM_VECTORS)(draft)
    return draft


@pytest.mark.parametrize(
    "draft_factory",
    [
        pytest.param(bundle_with_normalization, id="normalization"),
        pytest.param(bundle_with_vector_trouble, id="vector-trouble"),
        pytest.param(bundle_with_unknown_fields, id="unknown-fields"),
    ],
)
def test_vector_checks_are_pure_and_repeatable(
    draft_factory: Callable[[], BundleDraft], monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.3.12가 이 step의 로직까지 덮는다. 정규화가 있는 묶음을 두 번 검증한 결과가 같고, 파일,
    시각, 난수를 쓰지 않으며, 넘긴 묶음의 벡터 값을 바꾸지 않는다."""
    draft = draft_factory()
    draft_snapshot = copy.deepcopy(draft)
    bundle = to_read_bundle(draft)
    bundle_snapshot = copy.deepcopy(bundle)

    with monkeypatch.context() as patch:
        forbid_files_clock_and_randomness(patch)
        with pytest.raises(AssertionError):
            open(os.devnull)
        first = validate(bundle)
        second = validate(bundle)

    assert first == second
    assert bundle == bundle_snapshot
    assert draft == draft_snapshot
    if draft_factory is bundle_with_normalization:
        assert first.normalized_embeddings == (NormalizedEmbeddings(file=RANDOM_VECTORS, count=2),)
        assert first.book is not None
        # 결과의 벡터를 고쳐도 넘긴 묶음은 바뀌지 않는다. 받은 값을 그대로 담지 않고 복사했다.
        for scene in first.book.scenes:
            for values in scene.embeddings.values():
                assert isinstance(values, list)
                values[0] = 123.0
        assert bundle == bundle_snapshot


def test_vector_check_results_come_out_in_the_same_order_whatever_the_hash_seed() -> None:
    """같은 입력에는 다른 프로세스에서도 오류, 무시한 필드, 정규화한 수의 순서까지 같다."""
    script = (
        "import json\n"
        "from tests.admin.test_validation_vectors import bundle_with_vector_trouble, as_json\n"
        "from tests.admin.test_validation import validate_draft\n"
        "print(as_json(validate_draft(bundle_with_vector_trouble())))\n"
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

    here = json.loads(as_json(validate_draft(bundle_with_vector_trouble())))
    assert len(here["errors"]) >= 4, here
    assert len(here["ignored"]) >= 6, here
    assert here["normalized"], here
    assert outputs == [here, here]


def as_json(result: BookValidation) -> str:
    return json.dumps(
        {
            "errors": [[e.file, e.line_no, e.reason] for e in result.errors],
            "ignored": [[f.file, f.field] for f in result.ignored_fields],
            "normalized": [[n.file, n.count] for n in result.normalized_embeddings],
        }
    )


# --- ADR-046 numpy를 쓰지 않는다 ---------------------------------------------------------


def test_validation_computes_lengths_without_numpy() -> None:
    """벡터의 길이는 표준 라이브러리로 계산한다. numpy, pandas, pyarrow를 import하지 않는다."""
    modules = imported_modules(VALIDATION_PATH.read_text(encoding="utf-8"))

    top_level = {name.split(".")[0] for name in modules if not name.startswith(".")}
    assert top_level.isdisjoint({"numpy", "pandas", "pyarrow"}), top_level
