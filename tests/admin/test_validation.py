"""책 묶음을 검증하는 순수 로직의 테스트: 종류와 버전, manifest.json, 문장, 챕터, 장면.

TC-3.3.1 ~ TC-3.3.4, TC-3.3.6의 뒤의 경우, TC-3.3.11 ~ TC-3.3.13을 옮겼다(ADR-041 ~ ADR-045,
ADR-048, ADR-049). 벡터의 검사와 정규화, 무시한 필드, 챕터 본문의 조립은
tests/admin/test_validation_vectors.py가 본다. 여기의 케이스도 벡터 파일의 오류까지 모두 센다.

묶음은 tests/support/bundles.py의 normal_bundle()(testcase.md 머리의 "정상 묶음")을 한 곳씩 바꿔
to_read_bundle()로 넘긴다. zip과 데이터베이스를 쓰지 않는다. 어댑터가 읽지 못한 줄과 파일은, 읽은
묶음에서 그 줄이나 파일을 빼고 어댑터가 냈을 오류를 errors에 넣어 만든다(app/core/ports.py의
ReadBundle의 약속). 초안에서 줄을 빼면 뒤의 줄 번호가 당겨지므로 읽은 묶음에서 뺀다.

- "오류 하나"는 오류 목록에 그 file과 line_no의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이다
  (testcase.md 머리).
- reason은 글자 그대로 견주지 않고, 표에 적힌 필드 이름이나 값이 들어 있는지만 본다.
- 오류 목록 안의 순서는 판정하지 않는다. 다만 같은 입력에는 같은 순서여야 한다(TC-3.3.12).
- manifest.json 안의 자리는 점으로 잇고, 목록의 항목은 0부터 센 위치로 적는다(put, drop). 줄은
  1부터 센 줄 번호로 적는다(put_field 등).
"""

import ast
import builtins
import copy
import dataclasses
import datetime
import io
import json
import os
import pathlib
import random
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Self

import pytest

from app.admin.validation import BookValidation, IgnoredField, validate_book_bundle
from app.core.ports import (
    BookToStore,
    BundleError,
    EmbeddingModelInfo,
    MentionedTrack,
    ReadBundle,
    SceneToStore,
)
from tests.support.bundles import BundleDraft, normal_bundle, to_read_bundle, vector_file_name

REPO_ROOT = Path(__file__).resolve().parents[2]
VALIDATION_PATH = REPO_ROOT / "app" / "admin" / "validation.py"

MANIFEST = "manifest.json"
SENTENCES = "sentences.jsonl"
SCENES = "scenes.jsonl"
MUQ_VECTORS = "scene_embeddings.muq-mulan.parquet"

# 마이그레이션이 넣는 두 모델(testcase.md 머리). 순수 로직에는 등록된 모델의 목록을 인자로 넘긴다.
REGISTERED = (
    EmbeddingModelInfo(name="muq-mulan", dim=512),
    EmbeddingModelInfo(name="test-random", dim=512),
)
LABELS = ("valence", "arousal", "tags", "gems")
GEMS = (
    "wonder",
    "transcendence",
    "tenderness",
    "nostalgia",
    "peacefulness",
    "power",
    "joyful_activation",
    "tension",
    "sadness",
)


def validate(
    bundle: ReadBundle,
    *,
    accepted: int = 1,
    models: tuple[EmbeddingModelInfo, ...] = REGISTERED,
) -> BookValidation:
    return validate_book_bundle(
        bundle, registered_models=models, accepted_schema_version_no=accepted
    )


def validate_draft(draft: BundleDraft, *, accepted: int = 1) -> BookValidation:
    return validate(to_read_bundle(draft), accepted=accepted)


def error_keys(result: BookValidation) -> list[tuple[str, int | None]]:
    """오류마다 (file, line_no). reason은 글자 그대로 견주지 않는다."""
    return [(error.file, error.line_no) for error in result.errors]


def assert_single_error(result: BookValidation, file: str, line_no: int | None) -> BundleError:
    """오류 하나: 그 file과 line_no의 항목이 정확히 하나이고 다른 항목이 없다. 책은 없다."""
    assert error_keys(result) == [(file, line_no)], result.errors
    assert result.book is None
    return result.errors[0]


def assert_passes(result: BookValidation) -> BookToStore:
    """통과: 오류가 없고 책이 있다."""
    assert result.errors == (), result.errors
    assert result.book is not None
    return result.book


def scene_of(book: BookToStore, scene_id: str) -> SceneToStore:
    [scene] = [scene for scene in book.scenes if scene.external_id == scene_id]
    return scene


# --- 정상 묶음을 한 곳씩 바꾸는 도우미 ------------------------------------------------

Mutation = Callable[[BundleDraft], None]
LinesFile = Literal["sentences", "scenes"]


def changed(*mutations: Mutation) -> BundleDraft:
    """정상 묶음에 mutations를 차례로 적용한 초안."""
    draft = normal_bundle()
    for mutate in mutations:
        mutate(draft)
    return draft


def combine(*mutations: Mutation) -> Mutation:
    """여러 곳을 함께 바꾼다."""

    def mutate(draft: BundleDraft) -> None:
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

    def mutate(draft: BundleDraft) -> None:
        node, key = _slot(draft.manifest, path)
        node[key] = copy.deepcopy(value)

    return mutate


def drop(path: str) -> Mutation:
    """manifest.json에서 path의 필드를 뺀다."""

    def mutate(draft: BundleDraft) -> None:
        node, key = _slot(draft.manifest, path)
        del node[key]

    return mutate


def replace_manifest(value: Any) -> Mutation:
    def mutate(draft: BundleDraft) -> None:
        draft.manifest = copy.deepcopy(value)

    return mutate


def _lines(draft: BundleDraft, file: LinesFile) -> list[Any]:
    return draft.sentences if file == "sentences" else draft.scenes


def put_field(file: LinesFile, line_no: int, field: str, value: Any) -> Mutation:
    """file의 line_no번째 줄의 field에 value를 넣는다."""

    def mutate(draft: BundleDraft) -> None:
        _lines(draft, file)[line_no - 1][field] = copy.deepcopy(value)

    return mutate


def drop_field(file: LinesFile, line_no: int, field: str) -> Mutation:
    def mutate(draft: BundleDraft) -> None:
        del _lines(draft, file)[line_no - 1][field]

    return mutate


def replace_line(file: LinesFile, line_no: int, value: Any) -> Mutation:
    """file의 line_no번째 줄의 값을 통째로 바꾼다."""

    def mutate(draft: BundleDraft) -> None:
        _lines(draft, file)[line_no - 1] = copy.deepcopy(value)

    return mutate


def remove_line(file: LinesFile, line_no: int) -> Mutation:
    """file에서 line_no번째 줄을 뺀다. 뒤의 줄은 한 줄씩 당겨진다."""

    def mutate(draft: BundleDraft) -> None:
        del _lines(draft, file)[line_no - 1]

    return mutate


def set_lines(file: LinesFile, values: list[Any]) -> Mutation:
    def mutate(draft: BundleDraft) -> None:
        _lines(draft, file)[:] = copy.deepcopy(values)

    return mutate


def reorder_scenes(*line_nos: int) -> Mutation:
    """장면 파일의 줄을 line_nos의 순서로 다시 놓는다."""

    def mutate(draft: BundleDraft) -> None:
        draft.scenes[:] = [draft.scenes[line_no - 1] for line_no in line_nos]

    return mutate


def rename_model(old: str, new: str) -> Mutation:
    """manifest.json에서 모델의 이름을 embedding_models와 files.embeddings의 키에서 함께 바꾼다.

    실제 묶음에서 이름을 잘못 적으면 두 곳이 함께 틀린다. 이름 하나만 바꾸면 두 곳의 짝이 어긋난다는
    오류가 함께 나와서, 이름을 대소문자나 공백을 맞춰 견주는 틀린 구현도 오류를 낸다.
    """

    def mutate(draft: BundleDraft) -> None:
        for model in draft.manifest["embedding_models"]:
            if model["name"] == old:
                model["name"] = new
        embeddings = draft.manifest["files"]["embeddings"]
        embeddings[new] = embeddings.pop(old)

    return mutate


# --- 어댑터가 읽지 못한 줄과 파일 --------------------------------------------------------

UNREAD_LINE = "JSON으로 읽을 수 없는 줄입니다."
UNREAD_FILE = "묶음에 이 파일이 없습니다."


def without_lines(bundle: ReadBundle, file: str, *line_nos: int) -> ReadBundle:
    """어댑터가 file의 line_nos번째 줄을 읽지 못한 묶음.

    그 줄은 줄 목록에서 빠지고, errors에 그 줄의 오류가 있다. 나머지 줄의 번호는 그대로다.
    """
    return dataclasses.replace(
        bundle,
        jsonl_files={
            **bundle.jsonl_files,
            file: [line for line in bundle.jsonl_files[file] if line.line_no not in line_nos],
        },
        errors=[
            *bundle.errors,
            *(BundleError(file=file, reason=UNREAD_LINE, line_no=line_no) for line_no in line_nos),
        ],
    )


def without_file(bundle: ReadBundle, file: str, *, reported: bool = True) -> ReadBundle:
    """어댑터가 file을 읽지 못한 묶음. jsonl_files에 그 키가 없다.

    reported이면 errors에 그 파일의 오류가 있다(어댑터의 약속). 아니면 약속을 어긴 묶음이다.
    """
    return dataclasses.replace(
        bundle,
        jsonl_files={name: lines for name, lines in bundle.jsonl_files.items() if name != file},
        errors=[*bundle.errors, BundleError(file=file, reason=UNREAD_FILE)]
        if reported
        else list(bundle.errors),
    )


# --- TC-3.3.1 정상 묶음 -----------------------------------------------------------------


def test_normal_bundle_passes_with_the_book_as_in_the_bundle() -> None:
    """TC-3.3.1: 오류가 없고, 책 정보, 챕터의 번호·제목·범위, 장면의 ID·범위·캡션이 묶음과 같다."""
    draft = normal_bundle()

    result = validate_draft(draft)

    book = assert_passes(result)
    assert result.ignored_fields == ()
    assert result.normalized_embeddings == ()
    assert (book.id, book.title, book.author, book.language) == (
        "sample-novel",
        "견본 소설",
        "견본 작가",
        "ko",
    )
    assert [
        (c.chapter_no, c.title, c.first_sentence_idx, c.last_sentence_idx) for c in book.chapters
    ] == [(1, "제1장", 0, 5), (2, "제2장", 6, 9)]
    captions = {line["id"]: line["caption"] for line in draft.scenes}
    assert [
        (s.external_id, s.start_sentence_idx, s.end_sentence_idx, s.caption) for s in book.scenes
    ] == [
        ("s1", 0, 2, captions["s1"]),
        ("s2", 4, 5, captions["s2"]),
        ("s3", 6, 9, captions["s3"]),
    ]
    vectors = dict(draft.vectors[MUQ_VECTORS])
    for scene in book.scenes:
        assert (scene.valence, scene.arousal, scene.tags, scene.gems) == (None, None, None, None)
        assert scene.mentioned_tracks == ()
        assert {name: list(values) for name, values in scene.embeddings.items()} == {
            "muq-mulan": vectors[scene.external_id]
        }


def test_each_scene_carries_the_vector_of_every_model() -> None:
    draft = normal_bundle(models=(("muq-mulan", 512), ("test-random", 512)))

    book = assert_passes(validate_draft(draft))

    for scene in book.scenes:
        assert {name: list(values) for name, values in scene.embeddings.items()} == {
            model: dict(draft.vectors[vector_file_name(model)])[scene.external_id]
            for model in ("muq-mulan", "test-random")
        }


# --- TC-3.3.2 manifest.json의 경우 ------------------------------------------------------

LONGEST_BOOK_ID = "a" * 64
TOO_LONG_BOOK_ID = "a" * 65

# (바꾼 곳, reason에 들어 있어야 하는 것). 표의 "오류" 행을 모두 옮겼다. 한 칸에 /로 나뉜 경우는
# 각각 한 케이스다.
MANIFEST_ERROR_CASES = [
    pytest.param(drop("book"), "book", id="book-missing"),
    pytest.param(drop("book.id"), "book.id", id="book-id-missing"),
    pytest.param(put("book.id", 7), "book.id", id="book-id-number"),
    pytest.param(put("book.id", "Sample-Novel"), "book.id", id="book-id-uppercase"),
    pytest.param(put("book.id", "sample--novel"), "book.id", id="book-id-double-hyphen"),
    pytest.param(put("book.id", "sample_novel"), "book.id", id="book-id-underscore"),
    pytest.param(put("book.id", "-sample"), "book.id", id="book-id-leading-hyphen"),
    pytest.param(put("book.id", TOO_LONG_BOOK_ID), "book.id", id="book-id-65-chars"),
    # 표에 없는 경우. `$`는 끝의 줄바꿈 하나를 받아 주므로, re.match와 `$`로 판정하면 통과한다.
    pytest.param(put("book.id", "sample-novel\n"), "book.id", id="book-id-trailing-newline"),
    pytest.param(drop("book.title"), "book.title", id="book-title-missing"),
    pytest.param(drop("book.language"), "book.language", id="book-language-missing"),
    pytest.param(drop("created_at"), "created_at", id="created-at-missing"),
    pytest.param(put("book.author", 7), "book.author", id="book-author-number"),
    pytest.param(drop("book.chapters"), "chapters", id="chapters-missing"),
    pytest.param(put("book.chapters", []), "chapters", id="chapters-empty"),
    pytest.param(put("book.chapters", {}), "chapters", id="chapters-object"),
    pytest.param(put("book.chapters.1.chapter_no", 3), "chapter_no", id="chapter-no-skips"),
    pytest.param(
        combine(put("book.chapters.0.chapter_no", 2), put("book.chapters.1.chapter_no", 3)),
        "chapter_no",
        id="chapter-no-starts-at-2",
    ),
    pytest.param(
        put("book.chapters.0.first_sentence_idx", 1),
        "first_sentence_idx",
        id="first-chapter-starts-at-1",
    ),
    pytest.param(
        put("book.chapters.1.first_sentence_idx", 0),
        "first_sentence_idx",
        id="second-chapter-same-start",
    ),
    pytest.param(
        put("book.chapters.1.first_sentence_idx", 10),
        "first_sentence_idx",
        id="second-chapter-beyond-last-sentence",
    ),
    pytest.param(drop("book.chapters.0.title"), "title", id="chapter-title-missing"),
    pytest.param(put("book.chapters.0.chapter_no", True), "chapter_no", id="chapter-no-true"),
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
        put("files.embeddings.test-random", "scene_embeddings.test-random.parquet"),
        "test-random",
        id="files-embeddings-extra-model",
    ),
    pytest.param(drop("files"), "files", id="files-missing"),
    pytest.param(put("files", []), "files", id="files-list"),
    pytest.param(put("files.sentences", 7), "files.sentences", id="files-sentences-number"),
    pytest.param(put("schema_version_no", "1"), "schema_version_no", id="version-string"),
    pytest.param(replace_manifest([]), None, id="manifest-list"),
]


@pytest.mark.parametrize(("mutation", "in_reason"), MANIFEST_ERROR_CASES)
def test_manifest_case_is_rejected_with_manifest_errors(
    mutation: Mutation, in_reason: str | None
) -> None:
    """TC-3.3.2의 "오류" 행: manifest.json을 가리키는 오류가 하나 이상이고 다른 파일의 오류는 없다.

    오류는 모두 line_no가 없다.
    """
    result = validate_draft(changed(mutation))

    assert result.errors, "오류가 하나도 없다"
    assert all(error.file == MANIFEST and error.line_no is None for error in result.errors), (
        result.errors
    )
    assert result.book is None
    if in_reason is not None:
        assert any(in_reason in error.reason for error in result.errors), result.errors


@pytest.mark.parametrize("book_id", ["a1", LONGEST_BOOK_ID], ids=["a1", "64-chars"])
def test_book_id_in_the_format_passes(book_id: str) -> None:
    """TC-3.3.2: book.id가 a1이거나 영소문자 64자이면 통과한다."""
    book = assert_passes(validate_draft(changed(put("book.id", book_id))))

    assert book.id == book_id


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(drop("book.author"), id="missing"),
        pytest.param(put("book.author", None), id="null"),
    ],
)
def test_author_is_optional(mutation: Mutation) -> None:
    """TC-3.3.2: book.author를 빼거나 null로 적으면 통과하고, 결과의 저자가 없다."""
    book = assert_passes(validate_draft(changed(mutation)))

    assert book.author is None


def test_last_chapter_may_be_one_sentence() -> None:
    """TC-3.3.2: 둘째 챕터의 first_sentence_idx가 마지막 문장 인덱스 9이면 통과한다."""
    book = assert_passes(validate_draft(changed(put("book.chapters.1.first_sentence_idx", 9))))

    assert [(c.chapter_no, c.first_sentence_idx, c.last_sentence_idx) for c in book.chapters] == [
        (1, 0, 8),
        (2, 9, 9),
    ]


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
    draft = normal_bundle(models=(("extra-model", 4),))

    assert_passes(validate(to_read_bundle(draft), models=(EmbeddingModelInfo("extra-model", 4),)))
    error = assert_single_error(validate(to_read_bundle(draft)), MANIFEST, None)
    assert "extra-model" in error.reason


# --- TC-3.3.3 sentences.jsonl의 경우 ----------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 것). 모두 4번째 줄의 오류 하나다.
SENTENCE_LINE_4_CASES = [
    pytest.param(drop_field("sentences", 4, "idx"), "idx", id="idx-missing"),
    pytest.param(put_field("sentences", 4, "idx", "3"), "idx", id="idx-string"),
    pytest.param(put_field("sentences", 4, "idx", True), "idx", id="idx-true"),
    pytest.param(
        drop_field("sentences", 4, "is_paragraph_start"),
        "is_paragraph_start",
        id="paragraph-start-missing",
    ),
    pytest.param(
        put_field("sentences", 4, "is_paragraph_start", "true"),
        "is_paragraph_start",
        id="paragraph-start-string",
    ),
    pytest.param(drop_field("sentences", 4, "text"), "text", id="text-missing"),
    pytest.param(put_field("sentences", 4, "text", 7), "text", id="text-number"),
    pytest.param(replace_line("sentences", 4, [3, True, "본문"]), None, id="line-is-list"),
]


@pytest.mark.parametrize(("mutation", "in_reason"), SENTENCE_LINE_4_CASES)
def test_sentence_line_case_is_one_error_on_that_line(
    mutation: Mutation, in_reason: str | None
) -> None:
    """TC-3.3.3: 4번째 줄의 오류 하나. 뒤의 줄들에 "이어지지 않는다"는 오류가 따라 나오지 않는다."""
    error = assert_single_error(validate_draft(changed(mutation)), SENTENCES, 4)

    if in_reason is not None:
        assert in_reason in error.reason


@pytest.mark.parametrize(
    ("mutation", "line_no", "in_reason"),
    [
        pytest.param(remove_line("sentences", 1), 1, None, id="first-line-removed"),
        pytest.param(remove_line("sentences", 4), 4, "3", id="fourth-line-removed"),
        pytest.param(put_field("sentences", 4, "idx", 2), 4, None, id="idx-repeated"),
    ],
)
def test_broken_sentence_sequence_is_reported_on_that_line(
    mutation: Mutation, line_no: int, in_reason: str | None
) -> None:
    """TC-3.3.3: 인덱스가 0부터 빠짐없이 이어지지 않으면 sentences.jsonl의 오류가 하나 이상이다.

    그 가운데 그 줄을 가리키는 것이 있고, 4번째 줄을 뺀 경우는 reason에 기대한 인덱스 3이 있다.
    """
    result = validate_draft(changed(mutation))

    assert result.errors, "오류가 하나도 없다"
    assert all(error.file == SENTENCES for error in result.errors), result.errors
    assert any(
        error.line_no == line_no and (in_reason is None or in_reason in error.reason)
        for error in result.errors
    ), result.errors
    assert result.book is None


def test_sentences_file_without_lines_is_one_file_error() -> None:
    """TC-3.3.3: 줄이 하나도 없으면 sentences.jsonl의 line_no 없는 오류 하나다."""
    assert_single_error(validate_draft(changed(set_lines("sentences", []))), SENTENCES, None)


def test_unreadable_idx_counts_as_the_expected_index() -> None:
    """idx를 읽을 수 없는 줄은 기대한 인덱스를 가진 것으로 치고 이어서 센다."""
    result = validate_draft(
        changed(drop_field("sentences", 2, "idx"), put_field("sentences", 7, "idx", "6"))
    )

    assert Counter(error_keys(result)) == Counter([(SENTENCES, 2), (SENTENCES, 7)])


# --- TC-3.3.4 scenes.jsonl의 경우 -------------------------------------------------------


def test_scenes_file_without_lines_is_one_file_error() -> None:
    """TC-3.3.4: 줄이 하나도 없으면 scenes.jsonl의 line_no 없는 오류 하나다."""
    result = validate_draft(changed(set_lines("scenes", [])))

    assert error_keys(result) == [(SCENES, None)], result.errors
    assert result.book is None


# (줄 번호, 바꾼 곳, reason에 들어 있어야 하는 것들). 표에서 "n번째 줄의 오류"인 행을 모두 옮겼다.
# 표가 "벡터 파일을 가리키는 오류는 세지 않습니다"라고 적은 행(id의 중복, 없음, 숫자)도 이제
# 벡터 파일의 오류가 없음을 단언한다. 장면의 ID를 다 알 수 없거나 ID가 겹치면, 벡터가 없는 장면을
# 가리키는지 견주지 않기 때문이다.
SCENE_LINE_CASES = [
    pytest.param(2, put_field("scenes", 2, "id", "s1"), ("s1",), id="id-repeated"),
    pytest.param(2, drop_field("scenes", 2, "id"), ("id",), id="id-missing"),
    pytest.param(2, put_field("scenes", 2, "id", 2), ("id",), id="id-number"),
    pytest.param(
        2,
        put_field("scenes", 2, "end_sentence_idx", 3),
        ("end_sentence_idx",),
        id="end-before-start",
    ),
    pytest.param(
        3,
        put_field("scenes", 3, "end_sentence_idx", 10),
        ("10", "9"),
        id="end-beyond-last-sentence",
    ),
    pytest.param(
        1,
        put_field("scenes", 1, "start_sentence_idx", -1),
        ("start_sentence_idx",),
        id="start-negative",
    ),
    pytest.param(2, drop_field("scenes", 2, "caption"), ("caption",), id="caption-missing"),
    pytest.param(2, put_field("scenes", 2, "caption", 7), ("caption",), id="caption-number"),
    pytest.param(
        2,
        drop_field("scenes", 2, "mentioned_tracks"),
        ("mentioned_tracks",),
        id="mentioned-missing",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", None),
        ("mentioned_tracks",),
        id="mentioned-null",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", {"title": "Michelle"}),
        ("mentioned_tracks",),
        id="mentioned-object",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", [{"artist": "The Beatles"}]),
        ("title",),
        id="track-title-missing",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", [{"title": ""}]),
        ("title",),
        id="track-title-empty",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", [{"title": None}]),
        ("title",),
        id="track-title-null",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", [{"title": 7}]),
        ("title",),
        id="track-title-number",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", [{"title": "Michelle", "artist": 7}]),
        ("artist",),
        id="track-artist-number",
    ),
    pytest.param(
        2,
        put_field("scenes", 2, "mentioned_tracks", ["Michelle"]),
        ("mentioned_tracks",),
        id="track-is-string",
    ),
    pytest.param(1, put_field("scenes", 1, "valence", 1.5), ("valence",), id="valence-1.5"),
    pytest.param(
        1, put_field("scenes", 1, "arousal", -1.01), ("arousal",), id="arousal-minus-1.01"
    ),
    pytest.param(1, put_field("scenes", 1, "valence", "0.3"), ("valence",), id="valence-string"),
    pytest.param(1, put_field("scenes", 1, "valence", True), ("valence",), id="valence-true"),
    pytest.param(1, put_field("scenes", 1, "tags", []), ("tags",), id="tags-empty"),
    pytest.param(1, put_field("scenes", 1, "tags", [1]), ("tags",), id="tags-number"),
    pytest.param(1, put_field("scenes", 1, "tags", "sad"), ("tags",), id="tags-string"),
    pytest.param(1, put_field("scenes", 1, "gems", []), ("gems",), id="gems-empty"),
    pytest.param(1, put_field("scenes", 1, "gems", ["fear"]), ("fear",), id="gems-fear"),
    pytest.param(
        1,
        put_field("scenes", 1, "gems", ["sadness", "sadness"]),
        ("gems",),
        id="gems-repeated",
    ),
]


@pytest.mark.parametrize(("line_no", "mutation", "in_reason"), SCENE_LINE_CASES)
def test_scene_line_case_is_one_error_on_that_line(
    line_no: int, mutation: Mutation, in_reason: tuple[str, ...]
) -> None:
    """TC-3.3.4: 그 줄의 오류 하나. 벡터 파일을 가리키는 오류도 따라 나오지 않는다.

    caption의 행은 그 장면의 벡터가 "없는 장면을 가리킨다"는 오류가 따라 나오지 않는다는 뜻이고,
    id의 행은 장면의 ID를 다 알 수 없거나 ID가 겹쳐서 벡터가 가리키는 장면을 견주지 않는다는 뜻이다.
    """
    result = validate_draft(changed(mutation))

    assert error_keys(result) == [(SCENES, line_no)], result.errors
    assert result.book is None
    [error] = [error for error in result.errors if error.file == SCENES]
    for expected in in_reason:
        assert expected in error.reason, error.reason


def test_overlapping_scenes_are_one_error_naming_the_other_scene() -> None:
    """TC-3.3.4: s2를 문장 4~6으로 바꾸면 s3과 겹친다. 오류 하나이고 상대 장면의 ID를 담는다."""
    result = validate_draft(changed(put_field("scenes", 2, "end_sentence_idx", 6)))

    assert len(result.errors) == 1, result.errors
    [error] = result.errors
    assert (error.file, error.line_no) in {(SCENES, 2), (SCENES, 3)}
    assert ("s3" if error.line_no == 2 else "s2") in error.reason
    assert result.book is None


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param(reorder_scenes(3, 1, 2), id="lines-out-of-order"),
        pytest.param(
            combine(
                put_field("scenes", 2, "end_sentence_idx", 6),
                put_field("scenes", 3, "start_sentence_idx", 7),
            ),
            id="scene-across-chapters",
        ),
    ],
)
def test_scene_order_and_chapter_boundaries_are_not_rules(mutation: Mutation) -> None:
    """TC-3.3.4: 줄의 순서가 섞여도, 장면이 두 챕터에 걸쳐도 통과한다."""
    assert_passes(validate_draft(changed(mutation)))


@pytest.mark.parametrize(
    ("tracks", "expected"),
    [
        pytest.param([{"title": "Michelle"}], (MentionedTrack("Michelle", None),), id="no-artist"),
        pytest.param(
            [{"title": "Michelle", "artist": None}],
            (MentionedTrack("Michelle", None),),
            id="artist-null",
        ),
        pytest.param(
            [{"title": "Michelle", "artist": "The Beatles"}],
            (MentionedTrack("Michelle", "The Beatles"),),
            id="with-artist",
        ),
        pytest.param(
            [
                {"title": "Norwegian Wood (This Bird Has Flown)", "artist": "The Beatles"},
                {"title": "Michelle", "artist": None},
            ],
            (
                MentionedTrack("Norwegian Wood (This Bird Has Flown)", "The Beatles"),
                MentionedTrack("Michelle", None),
            ),
            id="two-tracks-in-order",
        ),
    ],
)
def test_mentioned_tracks_are_kept_as_written(
    tracks: list[dict[str, Any]], expected: tuple[MentionedTrack, ...]
) -> None:
    """TC-3.3.4: 받은 순서와 값 그대로 담기고, artist가 없으면 null(None)이다."""
    book = assert_passes(
        validate_draft(changed(put_field("scenes", 2, "mentioned_tracks", tracks)))
    )

    assert scene_of(book, "s2").mentioned_tracks == expected


def test_labels_written_as_null_are_the_same_as_not_written() -> None:
    """TC-3.3.4: 평가 라벨 네 필드를 모두 null로 적으면 통과하고, 적지 않은 것과 결과가 같다."""
    nulls = changed(
        *(put_field("scenes", line_no, label, None) for line_no in (1, 2, 3) for label in LABELS)
    )

    assert assert_passes(validate_draft(nulls)) == assert_passes(validate_draft(normal_bundle()))


@pytest.mark.parametrize(
    ("label", "value"),
    [("valence", -1), ("valence", 1), ("valence", 0), ("arousal", -1), ("arousal", 1)],
)
def test_valence_and_arousal_accept_the_closed_interval(label: str, value: int) -> None:
    """TC-3.3.4: valence를 -1, 1, 0으로, arousal을 -1, 1로 적으면 통과한다."""
    book = assert_passes(validate_draft(changed(put_field("scenes", 1, label, value))))

    assert getattr(scene_of(book, "s1"), label) == value


def test_tags_alone_are_accepted() -> None:
    """TC-3.3.4: tags만 적고 나머지 라벨은 적지 않아도 통과한다."""
    book = assert_passes(validate_draft(changed(put_field("scenes", 1, "tags", ["sad"]))))

    s1 = scene_of(book, "s1")
    assert (s1.valence, s1.arousal, s1.tags, s1.gems) == (None, None, ("sad",), None)


@pytest.mark.parametrize(
    "gems",
    [pytest.param(["sadness", "tension"], id="two"), pytest.param(list(GEMS), id="all-nine")],
)
def test_gems_from_the_nine_dimensions_are_accepted(gems: list[str]) -> None:
    """TC-3.3.4: gems를 ["sadness", "tension"]으로 적으면 통과한다. 아홉 값 모두 쓸 수 있다."""
    book = assert_passes(validate_draft(changed(put_field("scenes", 1, "gems", gems))))

    assert scene_of(book, "s1").gems == tuple(gems)


# --- 따라 나오는 오류를 만들지 않는다 ---------------------------------------------------


def test_missing_book_is_one_error() -> None:
    """book이 통째로 없으면 book.id, book.title 등이 없다는 오류를 따로 내지 않는다."""
    assert_single_error(validate_draft(changed(drop("book"))), MANIFEST, None)


@pytest.mark.parametrize(
    "line_nos",
    [
        pytest.param((4,), id="middle"),
        pytest.param((1,), id="first"),
        pytest.param((10,), id="last"),
        pytest.param((3, 4, 5), id="three-in-a-row"),
        pytest.param(tuple(range(1, 11)), id="every-line"),
    ],
)
def test_sentence_lines_the_adapter_could_not_read_add_no_error(line_nos: tuple[int, ...]) -> None:
    """어댑터가 읽지 못한 줄 때문에 "이어지지 않는다"나 "줄이 하나도 없다"는 오류를 내지 않는다.

    읽지 못한 줄도 문장 하나로 센다. 그래서 마지막 줄을 읽지 못해도 마지막 문장 인덱스는 9이고,
    문장 9를 가리키는 챕터와 장면이 "마지막 문장 인덱스를 넘는다"는 오류를 받지 않는다. 읽기의
    오류가 있으므로 책은 없다.
    """
    result = validate(without_lines(to_read_bundle(normal_bundle()), SENTENCES, *line_nos))

    assert result.errors == ()
    assert result.book is None


@pytest.mark.parametrize(
    "line_nos", [pytest.param((2,), id="one"), pytest.param((1, 2, 3), id="every-line")]
)
def test_scene_lines_the_adapter_could_not_read_add_no_error(line_nos: tuple[int, ...]) -> None:
    result = validate(without_lines(to_read_bundle(normal_bundle()), SCENES, *line_nos))

    assert error_keys(result) == [], result.errors
    assert result.book is None


def test_unread_sentences_file_skips_the_checks_that_need_sentences() -> None:
    """문장 파일을 읽지 못했으면 챕터와 장면이 마지막 문장 인덱스를 넘는지 보지 않는다."""
    draft = changed(
        put("book.chapters.1.first_sentence_idx", 100),
        put_field("scenes", 3, "end_sentence_idx", 100),
    )

    result = validate(without_file(to_read_bundle(draft), SENTENCES))

    assert result.errors == ()
    assert result.book is None


def test_unread_scenes_file_adds_no_error() -> None:
    result = validate(without_file(to_read_bundle(normal_bundle()), SCENES))

    assert error_keys(result) == [], result.errors
    assert result.book is None


@pytest.mark.parametrize("file", [SENTENCES, SCENES])
def test_named_file_missing_without_a_read_error_is_reported(file: str) -> None:
    """어댑터가 약속과 달리 오류 없이 파일을 빠뜨리면 그 파일의 오류 하나를 낸다.

    오류도 책도 없는 결과를 돌려주지 않기 위해서다.
    """
    result = validate(without_file(to_read_bundle(normal_bundle()), file, reported=False))

    assert error_keys(result) == [(file, None)], result.errors
    assert result.book is None


# 음악 묶음의 키(files.tracks)는 책 묶음의 규격에 없다. 어댑터는 묶음의 종류를 보지 않고 그 키에
# 적힌 파일도 읽으므로(ADR-048), 그 파일을 읽지 못한 오류가 읽은 묶음의 errors에 들어 있을 수 있다.
OUTSIDE_SPEC_FILE = "not-here.jsonl"


@pytest.mark.parametrize("line_no", [None, 1], ids=["whole-file", "one-line"])
def test_unread_file_named_only_by_a_key_outside_the_spec_does_not_block_the_book(
    line_no: int | None,
) -> None:
    """1차 리뷰 BEH-1. 규격에 없는 키는 무시한 필드이며, 그 키가 가리키는 파일을 읽지 못했다고 책을
    거부하지 않는다(docs/AI_CONTRACT.md 2절). 그 읽기 오류는 응답할 읽기 오류에도 들지 않는다."""
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = OUTSIDE_SPEC_FILE
    unread = BundleError(
        file=OUTSIDE_SPEC_FILE,
        reason=UNREAD_FILE if line_no is None else UNREAD_LINE,
        line_no=line_no,
    )

    result = validate(dataclasses.replace(to_read_bundle(draft), errors=[unread]))

    assert_passes(result)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="files.tracks"),)
    assert result.read_errors == ()


def test_vector_file_named_by_a_key_outside_the_spec_does_not_block_the_book() -> None:
    """2차 리뷰 BEH-1. 규격에 없는 키(files.tracks)가 그 묶음의 벡터 파일을 가리킨다.

    어댑터는 그 이름을 JSONL로도 읽어 오류를 내지만, 벡터 파일로는 읽었다. 오류에는 파일의 이름만
    있으므로 규격에 있는 키(files.embeddings)의 이름이라고 남기면, 무시한 필드 때문에 규격을 지킨
    책을 거부하게 된다(docs/AI_CONTRACT.md 2절).
    """
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = MUQ_VECTORS
    read_as_jsonl = BundleError(file=MUQ_VECTORS, reason="UTF-8로 읽을 수 없는 바이트가 있습니다.")
    bundle = to_read_bundle(draft)
    assert MUQ_VECTORS in bundle.vector_files  # 전제: 벡터 파일로는 읽었다.

    result = validate(dataclasses.replace(bundle, errors=[read_as_jsonl]))

    assert_passes(result)
    assert result.ignored_fields == (IgnoredField(file=MANIFEST, field="files.tracks"),)
    assert result.read_errors == ()


def test_read_errors_keep_the_book_files_even_if_a_key_outside_the_spec_names_them_too() -> None:
    """가드. 규격에 있는 키(files.scenes, files.embeddings)가 가리키는 파일의 읽기 오류는, 규격에
    없는 키가 같은 이름을 가리켜도 응답할 읽기 오류다. 순서도 그대로다."""
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = SCENES
    draft.manifest["files"]["segments"] = MUQ_VECTORS
    bundle = without_file(to_read_bundle(draft), SCENES)
    vector_error = BundleError(file=MUQ_VECTORS, reason=UNREAD_FILE)
    bundle = dataclasses.replace(
        bundle,
        vector_files={},
        errors=[*bundle.errors, vector_error],
    )

    result = validate(bundle)

    assert result.book is None
    assert result.read_errors == (BundleError(file=SCENES, reason=UNREAD_FILE), vector_error)


@pytest.mark.parametrize(
    "outside_keys", [(), ("tracks",), ("tracks", "segments")], ids=["none", "one", "two"]
)
def test_read_error_of_scenes_naming_the_vector_file_is_kept_even_if_it_was_read_as_vectors(
    outside_keys: tuple[str, ...],
) -> None:
    """3차 리뷰 TST-1. 규격에 있는 JSONL 키(files.scenes)가 그 묶음의 벡터 파일을 가리킨다.

    files.embeddings와 규격에 없는 키도 같은 이름을 가리키고, 그 파일은 벡터 파일로는 읽혔다.
    JSONL로 읽다 난 오류는 files.scenes의 오류이기도 하므로 응답할 읽기 오류다. 이 오류를 빼면
    오류가 없는데 책이 없는 결과가 되어 service가 500으로 끝난다.
    """
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = MUQ_VECTORS
    for key in outside_keys:
        draft.manifest["files"][key] = MUQ_VECTORS
    read_as_jsonl = BundleError(file=MUQ_VECTORS, reason="UTF-8로 읽을 수 없는 바이트가 있습니다.")
    bundle = without_file(to_read_bundle(draft), SCENES, reported=False)
    assert MUQ_VECTORS in bundle.vector_files  # 전제: 벡터 파일로는 읽었다.

    result = validate(dataclasses.replace(bundle, errors=[read_as_jsonl]))

    assert result.book is None
    assert result.read_errors == (read_as_jsonl,)


def test_unknown_sentences_file_name_is_one_manifest_error() -> None:
    """files.sentences가 문자열이 아니면 manifest.json의 오류 하나다.

    어느 파일인지 알 수 없으므로 문장에 기대는 검사를 건너뛴다.
    """
    draft = changed(
        put("files.sentences", 7),
        drop_field("sentences", 4, "text"),
        put("book.chapters.1.first_sentence_idx", 100),
        put_field("scenes", 3, "end_sentence_idx", 100),
    )

    error = assert_single_error(validate_draft(draft), MANIFEST, None)
    assert "files.sentences" in error.reason


def test_unknown_scenes_file_name_is_one_manifest_error() -> None:
    draft = changed(put("files.scenes", 7), put_field("scenes", 1, "valence", 1.5))

    result = validate_draft(draft)

    assert error_keys(result) == [(MANIFEST, None)], result.errors
    [error] = [error for error in result.errors if error.file == MANIFEST]
    assert "files.scenes" in error.reason
    assert result.book is None


@pytest.mark.parametrize(
    ("mutation", "line_no"),
    [
        pytest.param(
            combine(
                put_field("scenes", 2, "start_sentence_idx", 7),
                put_field("scenes", 2, "end_sentence_idx", 3),
            ),
            2,
            id="end-before-start",
        ),
        pytest.param(
            combine(
                put_field("scenes", 3, "end_sentence_idx", 10),
                put_field("scenes", 2, "end_sentence_idx", 6),
            ),
            3,
            id="beyond-last-sentence",
        ),
        pytest.param(
            combine(
                put_field("scenes", 1, "start_sentence_idx", -1),
                put_field("scenes", 1, "end_sentence_idx", 4),
            ),
            1,
            id="negative-start",
        ),
    ],
)
def test_scene_with_a_wrong_range_is_left_out_of_the_overlap_check(
    mutation: Mutation, line_no: int
) -> None:
    """범위가 틀린 장면은 겹침 검사에서 빠진다. 그 범위로 견주면 다른 장면과 겹친다."""
    assert_single_error(validate_draft(changed(mutation)), SCENES, line_no)


def test_repeated_scene_id_is_reported_on_each_later_line() -> None:
    result = validate_draft(
        changed(put_field("scenes", 2, "id", "s1"), put_field("scenes", 3, "id", "s1"))
    )

    assert Counter(error_keys(result)) == Counter([(SCENES, 2), (SCENES, 3)])


# --- TC-3.3.6 오류를 모두 모은다 --------------------------------------------------------


def test_errors_in_the_manifest_and_both_jsonl_files_are_all_returned() -> None:
    """manifest.json과 두 JSONL에 오류를 하나씩 넣으면 셋이 모두 나온다.

    첫 오류에서 멈추면 하나만 나온다.
    """
    result = validate_draft(
        changed(
            put("book.id", "Sample"),
            drop_field("sentences", 4, "text"),
            put_field("scenes", 1, "valence", 1.5),
        )
    )

    assert Counter(error_keys(result)) == Counter([(MANIFEST, None), (SENTENCES, 4), (SCENES, 1)])


def test_every_error_is_returned_without_a_cap() -> None:
    """TC-3.3.6의 뒤의 경우: 문장이 300개인 묶음의 모든 줄에서 text를 빼면 오류가 300개다."""
    sentences = [{"idx": idx, "is_paragraph_start": idx % 5 == 0} for idx in range(300)]

    result = validate_draft(changed(set_lines("sentences", sentences)))

    assert Counter(error_keys(result)) == Counter((SENTENCES, n) for n in range(1, 301))
    assert all("text" in error.reason for error in result.errors)


def test_errors_beyond_a_common_cap_are_all_returned() -> None:
    """오류가 흔한 상한(1000)을 넘어도 자르지 않는다(1차 리뷰 TST-4).

    문장 1500줄에서 text를 뺀다.
    """
    sentences = [{"idx": idx, "is_paragraph_start": idx % 5 == 0} for idx in range(1500)]

    result = validate_draft(changed(set_lines("sentences", sentences)))

    assert error_keys(result) == [(SENTENCES, n) for n in range(1, 1501)]


class CountingName(str):
    """다룰 때마다 수를 세는 이름. 모델과 파일의 이름이 늘 때 검증이 몇 번 다루는지 본다.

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
        return str.__contains__(self, str(key))

    def __getitem__(self, key: Any) -> str:
        CountingName.uses += 1
        return str.__getitem__(self, key)

    def __str__(self) -> str:
        CountingName.uses += 1
        return str.__str__(self)

    def __getattribute__(self, name: str) -> Any:
        CountingName.uses += 1
        return super().__getattribute__(name)


def unregistered_models_bundle(count: int) -> ReadBundle:
    """등록되지 않은 모델 count개가 저마다 읽지 못한 벡터 파일을 가리키는 묶음.

    모델과 벡터 파일의 이름은 세는 이름(CountingName)이다.
    """
    names = [CountingName(f"model-{n}") for n in range(count)]
    draft = normal_bundle()
    draft.manifest["embedding_models"] = [{"name": name, "dim": 512} for name in names]
    draft.manifest["files"]["embeddings"] = {
        name: CountingName(f"vectors-{n}.parquet") for n, name in enumerate(names)
    }
    read_errors = [
        BundleError(file=CountingName(f"vectors-{n}.parquet"), reason=UNREAD_FILE)
        for n in range(count)
    ]
    return to_read_bundle(draft, errors=read_errors)


def unregistered_models_uses(count: int) -> int:
    """unregistered_models_bundle(count)을 검증하며 이름을 다룬 횟수."""
    bundle = unregistered_models_bundle(count)
    CountingName.uses = 0
    result = validate(bundle)
    assert error_keys(result) == [(MANIFEST, None)] * count
    return CountingName.uses


def test_many_model_names_are_checked_without_comparing_every_pair() -> None:
    """모델과 벡터 파일의 이름이 늘어도 견주는 횟수가 이름 수의 제곱으로 늘지 않는다.

    2차 리뷰 SEC-1. 등록되지 않은 모델 n개가 저마다 읽지 못한 벡터 파일을 가리킨다. 이름을
    목록에서 `in`으로 찾거나, 읽지 못한 파일마다 읽기 오류 전체를 훑으면 n²/2번씩 견준다. 그러면
    수백 KB의 묶음 하나로 검증 스레드를 수십 초 붙잡을 수 있다. 찾을 때마다 집합을 새로 만들어도
    n²번 해시한다(3차 리뷰 TST-1). 그래서 다룬 횟수를 이름 수가 4배인 경우와도 견준다. 비례하면
    4배이고 제곱이면 16배다.
    """
    count = 1000
    bundle = unregistered_models_bundle(count)
    CountingName.comparisons = 0

    result = validate(bundle)

    # 전제: 이름마다 등록되지 않은 모델의 오류가 하나씩이고, 읽지 못한 파일의 오류를 더하지 않는다.
    assert error_keys(result) == [(MANIFEST, None)] * count
    assert CountingName.comparisons < 5 * count
    small, large = unregistered_models_uses(count // 4), unregistered_models_uses(count)
    assert large < 6 * small


# --- 저장할 수 없는 글자 (1차 리뷰 COR-1) ------------------------------------------------


def rename_vector(old: str, new: str) -> Mutation:
    """벡터 파일에서 장면 old를 가리키는 행의 id를 new로 바꾼다."""

    def mutate(draft: BundleDraft) -> None:
        rows = draft.vectors[MUQ_VECTORS]
        [position] = [n for n, (row_id, _) in enumerate(rows) if row_id == old]
        rows[position] = (new, rows[position][1])

    return mutate


# (file, line_no, 바꾼 곳, 넣은 값, reason에 들어 있어야 하는 것). U+0000은 데이터베이스가 글자로
# 저장하지 못하고, 짝이 없는 서로게이트는 UTF-8로 나타낼 수 없다(docs/AI_CONTRACT.md 2절). JSON의
# \u0000과 \ud800 같은 이스케이프로 묶음에 들어올 수 있다. 넣은 값의 나머지 글자는 reason의
# 문장에 없는 낱말로 둔다. reason에 값이 이스케이프되어 실려도 알아보기 위해서다.
UNSTORABLE_CASES = [
    pytest.param(
        MANIFEST,
        None,
        put("book.title", "견본\u0000소설"),
        "견본\u0000소설",
        ("book.title", "3번째 글자(U+0000)"),
        id="title",
    ),
    pytest.param(
        MANIFEST,
        None,
        put("book.author", "견본\ud800"),
        "견본\ud800",
        ("book.author", "3번째 글자(U+D800)"),
        id="author",
    ),
    pytest.param(
        MANIFEST,
        None,
        put("book.language", "ko\u0000kr"),
        "ko\u0000kr",
        ("book.language", "3번째 글자(U+0000)"),
        id="language",
    ),
    pytest.param(
        MANIFEST,
        None,
        put("book.chapters.1.title", "둘째\udfff장면"),
        "둘째\udfff장면",
        ("book.chapters.1.title", "3번째 글자(U+DFFF)"),
        id="chapter-title",
    ),
    pytest.param(
        SENTENCES,
        4,
        put_field("sentences", 4, "text", "문장의\u0000앞뒤"),
        "문장의\u0000앞뒤",
        ("text", "4번째 글자(U+0000)"),
        id="text-nul",
    ),
    pytest.param(
        SENTENCES,
        4,
        put_field("sentences", 4, "text", "문장의\ud800앞뒤"),
        "문장의\ud800앞뒤",
        ("text", "4번째 글자(U+D800)"),
        id="text-surrogate",
    ),
    pytest.param(
        SCENES,
        1,
        put_field("scenes", 1, "caption", "calm\udfff"),
        "calm\udfff",
        ("caption", "5번째 글자(U+DFFF)"),
        id="caption",
    ),
    pytest.param(
        SCENES,
        1,
        combine(
            put_field("scenes", 1, "id", "scene\u0000one"), rename_vector("s1", "scene\u0000one")
        ),
        "scene\u0000one",
        ("id", "6번째 글자(U+0000)"),
        id="scene-id",
    ),
    pytest.param(
        SCENES,
        1,
        put_field("scenes", 1, "tags", ["calm", "sad\u0000ness"]),
        "sad\u0000ness",
        ("tags.1", "4번째 글자(U+0000)"),
        id="tag",
    ),
    pytest.param(
        SCENES,
        1,
        put_field("scenes", 1, "mentioned_tracks", [{"title": "곡명\u0000끝", "artist": None}]),
        "곡명\u0000끝",
        ("mentioned_tracks.0.title", "3번째 글자(U+0000)"),
        id="track-title",
    ),
    pytest.param(
        SCENES,
        1,
        put_field("scenes", 1, "mentioned_tracks", [{"title": "곡", "artist": "가수\ud800명"}]),
        "가수\ud800명",
        ("mentioned_tracks.0.artist", "3번째 글자(U+D800)"),
        id="track-artist",
    ),
]


def readable_parts(value: str) -> list[str]:
    """value에서 저장할 수 없는 글자를 뺀 나머지 가운데 두 글자 이상인 토막."""
    return [part for part in re.split("[\x00\ud800-\udfff]", value) if len(part) >= 2]


@pytest.mark.parametrize(("file", "line_no", "mutation", "value", "in_reason"), UNSTORABLE_CASES)
def test_text_that_cannot_be_stored_is_one_error_on_that_field(
    file: str, line_no: int | None, mutation: Mutation, value: str, in_reason: tuple[str, ...]
) -> None:
    """저장하는 문자열에 U+0000이나 짝이 없는 서로게이트가 있으면 그 자리의 오류 하나다.

    검증을 통과시키면 저장하다가 데이터베이스의 오류로 위치 없는 500이 된다. reason에는 받은 값
    대신 그 글자의 위치와 코드 포인트가 있다(TC-3.3.14, 4차 리뷰 TST-4). 받은 값은 문장의 본문이나
    캡션일 수 있고, 그 글자는 보이지 않거나 응답에 쓸 수 없다.
    """
    error = assert_single_error(validate_draft(changed(mutation)), file, line_no)

    for expected in in_reason:
        assert expected in error.reason, error.reason
    assert value not in error.reason, error.reason
    for part in readable_parts(value):
        assert part not in error.reason, (part, error.reason)


@pytest.mark.parametrize("scene_id", ["s1\u0000", "s1\ud800"], ids=["nul", "surrogate"])
def test_scene_id_that_cannot_be_stored_adds_no_vector_errors(scene_id: str) -> None:
    """장면 ID에 저장할 수 없는 글자가 있으면 그 줄의 오류 하나다(2차 리뷰 COR-2).

    벡터 파일은 그 장면을 원래의 ID(s1)로 가리킨다. Parquet의 문자열은 UTF-8이라 짝이 없는
    서로게이트를 담을 수 없고, U+0000도 만드는 쪽이 빼고 적기 쉽다. 장면 ID를 고치면 벡터 파일은
    맞으므로, "없는 장면을 가리킨다"와 "장면에 벡터가 없다"는 따라 나오는 오류다.
    """
    result = validate_draft(changed(put_field("scenes", 1, "id", scene_id)))

    error = assert_single_error(result, SCENES, 1)
    assert "id" in error.reason


# --- 장면 ID의 길이 (TC-3.3.4의 표, 3차 리뷰 COR-1) ---------------------------------------


@pytest.mark.parametrize(
    "scene_id",
    [pytest.param("s" * 201, id="ascii-201-bytes"), pytest.param("장" * 67, id="hangul-201-bytes")],
)
def test_scene_id_longer_than_200_bytes_is_one_error_on_that_line(scene_id: str) -> None:
    """장면 ID는 UTF-8로 200바이트 이하다(AI_CONTRACT.md 4.3절, ADR-050). 넘으면 그 줄의 오류다.

    오류는 하나뿐이다. 벡터 파일도 같은 ID로 가리키지만 벡터 파일의 오류는 따라 나오지 않는다.
    검증을 통과시키면 scenes의 유니크 인덱스가 긴 키를 받지 못해, 저장에서 위치 없는 500이 된다.
    """
    result = validate_draft(
        changed(put_field("scenes", 1, "id", scene_id), rename_vector("s1", scene_id))
    )

    error = assert_single_error(result, SCENES, 1)
    assert "200바이트" in error.reason, error.reason
    assert scene_id not in error.reason


@pytest.mark.parametrize(
    "scene_id",
    [
        pytest.param("s" * 200, id="ascii-200-bytes"),
        pytest.param("장" * 66 + "ab", id="hangul-200-bytes"),
    ],
)
def test_scene_id_of_200_bytes_is_accepted(scene_id: str) -> None:
    """상한과 같은 200바이트는 받는다."""
    result = validate_draft(
        changed(put_field("scenes", 1, "id", scene_id), rename_vector("s1", scene_id))
    )

    book = assert_passes(result)
    assert scene_of(book, scene_id).external_id == scene_id


LONG_SCENE_ID = "s" * 201


def add_vector_row(row_id: str) -> Mutation:
    """벡터 파일에 row_id의 행을 더한다. 값은 첫 행의 벡터를 그대로 쓴다."""

    def mutate(draft: BundleDraft) -> None:
        rows = draft.vectors[MUQ_VECTORS]
        rows.append((row_id, list(rows[0][1])))

    return mutate


@pytest.mark.parametrize(
    "scene_id",
    [
        pytest.param(LONG_SCENE_ID, id="ascii-201-bytes"),
        pytest.param("장" * 67, id="hangul-201-bytes"),
    ],
)
def test_scene_id_longer_than_200_bytes_adds_no_errors_for_vectors_under_the_old_id(
    scene_id: str,
) -> None:
    """벡터 파일이 그 장면을 원래의 ID(s1)로 가리켜도 오류는 장면 줄의 것 하나다(4차 리뷰 TST-2).

    장면 ID를 200바이트 이하로 고치면 벡터 파일은 맞을 수 있다. 그래서 "없는 장면(s1)을
    가리킨다"와 "장면에 벡터가 없다"는 따라 나오는 오류다. 긴 ID를 장면의 ID로 받아 견주면 이
    둘이 나온다. 한글 67자는 201바이트이므로, 길이를 글자 수로 세면 이 둘이 나온다.
    """
    result = validate_draft(changed(put_field("scenes", 1, "id", scene_id)))

    error = assert_single_error(result, SCENES, 1)
    assert "200바이트" in error.reason, error.reason


def test_scene_id_longer_than_200_bytes_does_not_hide_rows_pointing_to_missing_scenes() -> None:
    """긴 장면 ID가 있어도 다른 행의 "없는 장면을 가리킨다"는 견준다(4차 리뷰 COR-1).

    벡터 파일이 긴 ID를 그대로 가리키므로, 장면 파일에 없는 ID(ghost)의 행은 그 장면의 벡터일 수
    없다. 이 오류를 내지 않으면 텍스트팀은 ID를 고쳐 다시 올린 뒤에야 ghost를 안다.
    """
    result = validate_draft(
        changed(
            put_field("scenes", 1, "id", LONG_SCENE_ID),
            rename_vector("s1", LONG_SCENE_ID),
            add_vector_row("ghost"),
        )
    )

    assert Counter(error_keys(result)) == Counter([(SCENES, 1), (MUQ_VECTORS, None)])
    [vector_error] = [error for error in result.errors if error.file == MUQ_VECTORS]
    assert "ghost" in vector_error.reason, vector_error.reason
    assert result.book is None


def test_repeated_scene_id_longer_than_200_bytes_is_a_duplicate_not_a_vector_error() -> None:
    """두 장면이 같은 긴 ID이면 두 줄의 길이 오류와 2번째 줄의 중복이다(4차 리뷰 COR-1).

    저장할 수 있는 길이의 ID가 겹칠 때와 같이, 벡터 파일의 "벡터가 2개 있다"는 따라 나오지 않는다.
    겹친 줄의 장면이 원래 어느 ID였는지 알 수 없기 때문이다.
    """
    result = validate_draft(
        changed(
            put_field("scenes", 1, "id", LONG_SCENE_ID),
            put_field("scenes", 2, "id", LONG_SCENE_ID),
            rename_vector("s1", LONG_SCENE_ID),
            rename_vector("s2", LONG_SCENE_ID),
        )
    )

    assert Counter(error_keys(result)) == Counter([(SCENES, 1), (SCENES, 2), (SCENES, 2)])
    second_line = [error.reason for error in result.errors if error.line_no == 2]
    assert any("200바이트" in reason for reason in second_line), second_line
    assert any("1번째 줄" in reason and "중복" in reason for reason in second_line), second_line
    assert all(LONG_SCENE_ID not in error.reason for error in result.errors), result.errors


def test_characters_outside_the_basic_plane_are_stored_as_they_are() -> None:
    """짝이 맞는 글자(이모지 같은 BMP 밖의 글자)는 저장할 수 있으므로 받는다."""
    draft = changed(
        put("book.title", "견본 소설 😀"),
        put_field("sentences", 4, "text", "웃었다 😀"),
        put_field("scenes", 1, "caption", "calm piano 🎹"),
    )

    book = assert_passes(validate_draft(draft))

    assert book.title == "견본 소설 😀"
    assert scene_of(book, "s1").caption == "calm piano 🎹"


# --- TC-3.3.11 받지 않는 종류와 버전 ----------------------------------------------------

# (바꾼 곳, reason에 들어 있어야 하는 것). 앞의 셋이 TC-3.3.11이고, 나머지는 manifest.json으로
# 묶음의 종류나 버전을 받을 수 없는 다른 경우다.
STOPPING_CASES = [
    pytest.param(put("bundle_type", "music"), "music", id="tc-3.3.11-music"),
    pytest.param(put("bundle_type", "audio"), "audio", id="tc-3.3.11-audio"),
    pytest.param(put("schema_version_no", 2), "2", id="tc-3.3.11-version-2"),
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
    """TC-3.3.11: manifest.json의 오류 하나만 나오고, 어긋난 줄이 있는 JSONL은 검사하지 않는다."""
    draft = changed(
        mutation, drop_field("sentences", 4, "text"), put_field("scenes", 1, "valence", 1.5)
    )

    error = assert_single_error(validate_draft(draft), MANIFEST, None)
    if in_reason is not None:
        assert in_reason in error.reason


# --- TC-3.3.12 순수 함수 ----------------------------------------------------------------


def bundle_with_many_errors() -> BundleDraft:
    """여러 파일, 여러 종류의 오류를 담은 묶음. 한 필드에 어긋난 값이 여럿인 곳도 있다."""
    draft = normal_bundle(models=(("muq-mulan", 512), ("test-random", 512)))
    combine(
        put("book.id", "Sample"),
        put("embedding_models.1.name", "Test-Random"),
        put("files.embeddings.extra-b", "b.parquet"),
        put("files.embeddings.extra-a", "a.parquet"),
        drop_field("sentences", 4, "text"),
        put_field("sentences", 7, "idx", "6"),
        put_field("scenes", 1, "valence", 1.5),
        put_field("scenes", 1, "gems", ["fear", "joy", "sadness", "sadness", "tension", "tension"]),
        put_field("scenes", 2, "id", "s1"),
        put_field("scenes", 3, "end_sentence_idx", 10),
    )(draft)
    return draft


class Forbidden:
    """부르면 실패하는 가짜. 검증이 파일, 시각, 난수에 손대면 이것이 불린다."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"검증이 {self.name}을(를) 불렀다")


class _ClockFreeDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz: datetime.tzinfo | None = None) -> Self:
        raise AssertionError("검증이 datetime.now를 불렀다")

    @classmethod
    def utcnow(cls) -> Self:
        raise AssertionError("검증이 datetime.utcnow를 불렀다")

    @classmethod
    def today(cls) -> Self:
        raise AssertionError("검증이 datetime.today를 불렀다")


class _ClockFreeDate(datetime.date):
    @classmethod
    def today(cls) -> Self:
        raise AssertionError("검증이 date.today를 불렀다")


CLOCK_FUNCTIONS = (
    "time",
    "time_ns",
    "monotonic",
    "monotonic_ns",
    "perf_counter",
    "perf_counter_ns",
    "process_time",
    "localtime",
    "gmtime",
)


def forbid_files_clock_and_randomness(patch: pytest.MonkeyPatch) -> None:
    """파일을 여는 함수, 시각을 읽는 함수, 난수 모듈의 함수를 부르면 실패하는 가짜로 바꾼다."""
    patch.setattr(builtins, "open", Forbidden("open"))
    patch.setattr(io, "open", Forbidden("io.open"))
    patch.setattr(os, "open", Forbidden("os.open"))
    patch.setattr(os, "urandom", Forbidden("os.urandom"))
    for method in ("open", "read_text", "read_bytes"):
        patch.setattr(pathlib.Path, method, Forbidden(f"Path.{method}"))
    for name in CLOCK_FUNCTIONS:
        patch.setattr(time, name, Forbidden(f"time.{name}"))
    patch.setattr(datetime, "datetime", _ClockFreeDatetime)
    patch.setattr(datetime, "date", _ClockFreeDate)
    for name in dir(random):
        if not name.startswith("_") and callable(getattr(random, name)):
            patch.setattr(random, name, Forbidden(f"random.{name}"))


@pytest.mark.parametrize(
    "draft_factory",
    [
        pytest.param(bundle_with_many_errors, id="many-errors"),
        pytest.param(normal_bundle, id="normal"),
    ],
)
def test_validation_is_pure_and_repeatable(
    draft_factory: Callable[[], BundleDraft], monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.3.12: 같은 묶음을 두 번 검증한 결과가 같고, 파일, 시각, 난수를 쓰지 않으며, 묶음을
    바꾸지 않는다."""
    draft = draft_factory()
    draft_snapshot = copy.deepcopy(draft)
    bundle = to_read_bundle(draft)
    bundle_snapshot = copy.deepcopy(bundle)

    with monkeypatch.context() as patch:
        forbid_files_clock_and_randomness(patch)
        # 전제: 가짜가 실제로 끼워졌다. 끼워지지 않았으면 아래 검사는 언제나 초록이다.
        with pytest.raises(AssertionError):
            open(os.devnull)
        with pytest.raises(AssertionError):
            time.time()
        with pytest.raises(AssertionError):
            datetime.datetime.now()
        assert isinstance(random.random, Forbidden)
        assert isinstance(random.shuffle, Forbidden)

        first = validate(bundle)
        second = validate(bundle)

    assert first == second
    assert bundle == bundle_snapshot
    assert draft == draft_snapshot


def test_errors_come_out_in_the_same_order_whatever_the_hash_seed() -> None:
    """같은 입력에는 다른 프로세스에서도 오류의 순서까지 같다.

    집합의 순서는 문자열 해시의 시드에 따라 프로세스마다 달라지므로, 한 프로세스 안에서 두 번
    부르는 것으로는 알 수 없다. 시드를 바꾼 두 프로세스와 이 프로세스의 결과를 견준다.
    """
    script = (
        "import json\n"
        "from tests.admin.test_validation import bundle_with_many_errors, validate_draft\n"
        "result = validate_draft(bundle_with_many_errors())\n"
        "print(json.dumps([[e.file, e.line_no, e.reason] for e in result.errors]))\n"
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

    result = validate_draft(bundle_with_many_errors())
    here = [[error.file, error.line_no, error.reason] for error in result.errors]
    assert len(here) >= 10, here
    assert outputs == [here, here]


# --- TC-3.3.13 받는 규격 버전 번호 ------------------------------------------------------


def test_accepted_schema_version_comes_from_the_argument() -> None:
    """TC-3.3.13: 받는 번호를 2로 넘기면 2인 묶음은 통과하고, 1인 묶음은 manifest.json의 오류
    하나이며 reason에 받은 번호 1과 받는 번호 2가 있다."""
    assert_passes(validate_draft(changed(put("schema_version_no", 2)), accepted=2))

    error = assert_single_error(validate_draft(normal_bundle(), accepted=2), MANIFEST, None)
    assert "1" in error.reason
    assert "2" in error.reason


# --- ADR-048 의존 방향 ------------------------------------------------------------------


def imported_modules(source: str) -> set[str]:
    """소스가 import하는 모듈의 이름. 함수 안의 import도 센다.

    `from a.b import c`는 a.b로 세고, 상대 import는 앞에 점을 붙여 센다(`from . import x`는 ".").
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add("." * node.level + (node.module or ""))
    return found


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from app.core.ports import BundleError", {"app.core.ports"}),
        ("import app.books.repository", {"app.books.repository"}),
        ("from app.core import config", {"app.core"}),
        ("from . import service", {"."}),
        ("from ..books.models import BookModel", {"..books.models"}),
        ("def f():\n    import sqlalchemy\n    return sqlalchemy", {"sqlalchemy"}),
        ("import re, json", {"re", "json"}),
        ("text = 'import pyarrow'", set()),
    ],
)
def test_imported_modules_detector(source: str, expected: set[str]) -> None:
    # 아래 검사가 import를 놓치면 검증 로직이 다른 기능 폴더를 import해도 초록이 된다.
    assert imported_modules(source) == expected


def test_validation_imports_only_ports_from_app() -> None:
    """app/admin/validation.py가 import하는 app/의 모듈은 app/core/ports.py와 공통 모듈
    app/admin/validation_common.py뿐이다(ADR-048, ADR-066).

    언급된 곡의 곡 ID를 읽는 스트리밍 서비스의 등록표 app/core/streaming.py도 import한다(ADR-075).
    """
    modules = imported_modules(VALIDATION_PATH.read_text(encoding="utf-8"))

    app_modules = {
        name for name in modules if name.startswith(".") or name == "app" or name.startswith("app.")
    }
    assert app_modules == {"app.core.ports", "app.core.streaming", "app.admin.validation_common"}


# 검증 로직이 import하지 않는 것. 데이터베이스와 웹 프레임워크와 벡터 파일의 형식(ADR-046, ADR-048),
# 그리고 파일, 네트워크, 시각, 난수에 닿는 표준 라이브러리다(순수 함수).
FORBIDDEN_IMPORTS = frozenset(
    {
        "sqlalchemy",
        "asyncpg",
        "fastapi",
        "starlette",
        "pyarrow",
        "httpx",
        "os",
        "io",
        "pathlib",
        "socket",
        "time",
        "datetime",
        "random",
        "secrets",
        "uuid",
    }
)


def test_validation_imports_no_framework_storage_clock_or_randomness() -> None:
    modules = imported_modules(VALIDATION_PATH.read_text(encoding="utf-8"))

    top_level = {name.split(".")[0] for name in modules if not name.startswith(".")}
    assert top_level.isdisjoint(FORBIDDEN_IMPORTS), top_level & FORBIDDEN_IMPORTS
