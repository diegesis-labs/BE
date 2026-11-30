"""책 묶음의 테스트 도우미(tests/support/bundles.py)가 지키는 약속의 테스트.

어댑터, 검증, service, router, 예시 묶음의 테스트는 이 도우미가 만든 "정상 묶음"을 한 곳씩 바꿔
쓰고, 가짜 BundleReader와 가짜 BookStore가 남긴 기록으로 "읽었다", "저장을 부탁했다", "저장하지
않았다"를 판정한다. repository와 service의 테스트는 normal_book_to_store()가 만든, 검증을 마친
정상 묶음의 책을 쓴다. 도우미가 docs/backlog/epic-3/testcase.md 머리의 "정상 묶음"과 다르거나
기록을 빠뜨리면, 그 테스트들이 문서와 다른 묶음을 시험하거나 틀린 구현을 통과시킨다.

그래서 이 파일의 기대값은 도우미의 상수를 가져오지 않고 testcase.md에 적힌 값을 그대로 적는다.
"""

import asyncio
import io
import json
import math
import threading
import zipfile
from array import array
from collections.abc import Callable, Iterable
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.core.ports import (
    BookStore,
    BookToStore,
    BundleError,
    BundleReader,
    ChapterToStore,
    EmbeddingModelInfo,
    JsonLine,
    MentionedTrack,
    SceneToStore,
    VectorRow,
)
from tests.support.bundles import (
    FakeBookStore,
    FakeBundleReader,
    normal_book_to_store,
    normal_bundle,
    to_read_bundle,
    to_zip_bytes,
    unit_vector,
)

MUQ_FILE = "scene_embeddings.muq-mulan.parquet"
TEST_MODEL_FILE = "scene_embeddings.test-model.parquet"


def length(values: Iterable[float]) -> float:
    return math.sqrt(math.fsum(value * value for value in values))


def is_float32(value: float) -> bool:
    """32비트 실수로 바꿔도 값이 그대로인가. 벡터 파일에 32비트로 써도 값이 그대로라는 뜻이다."""
    return array("f", [value])[0] == value


# --- normal_bundle: testcase.md의 "정상 묶음" ----------------------------------


def test_normal_bundle_manifest_is_the_testcase_manifest() -> None:
    assert normal_bundle().manifest == {
        "bundle_type": "book",
        "schema_version_no": 1,
        "created_at": "2026-11-24T09:30:00Z",
        "book": {
            "id": "sample-novel",
            "title": "견본 소설",
            "author": "견본 작가",
            "language": "ko",
            "chapters": [
                {"chapter_no": 1, "title": "제1장", "first_sentence_idx": 0},
                {"chapter_no": 2, "title": "제2장", "first_sentence_idx": 6},
            ],
        },
        "embedding_models": [{"name": "muq-mulan", "dim": 512}],
        "files": {
            "sentences": "sentences.jsonl",
            "scenes": "scenes.jsonl",
            "embeddings": {"muq-mulan": MUQ_FILE},
        },
    }


def test_normal_bundle_has_ten_sentences_with_paragraph_starts_only_at_0_3_6_8() -> None:
    sentences = normal_bundle().sentences

    # n번째 항목이 idx n-1이다.
    assert [sentence["idx"] for sentence in sentences] == list(range(10))
    assert [sentence["idx"] for sentence in sentences if sentence["is_paragraph_start"]] == [
        0,
        3,
        6,
        8,
    ]
    for sentence in sentences:
        assert set(sentence) == {"idx", "is_paragraph_start", "text"}
        assert type(sentence["is_paragraph_start"]) is bool
        assert isinstance(sentence["text"], str)
        assert sentence["text"].strip()
    # 문장마다 본문이 달라서, 챕터 본문을 조립한 결과에서 어느 문장인지 가려낼 수 있다.
    assert len({sentence["text"] for sentence in sentences}) == 10


def test_normal_bundle_scenes_cover_every_sentence_but_3() -> None:
    scenes = normal_bundle().scenes

    assert [
        (scene["id"], scene["start_sentence_idx"], scene["end_sentence_idx"]) for scene in scenes
    ] == [("s1", 0, 2), ("s2", 4, 5), ("s3", 6, 9)]
    covered = {
        idx
        for scene in scenes
        for idx in range(scene["start_sentence_idx"], scene["end_sentence_idx"] + 1)
    }
    assert covered == set(range(10)) - {3}
    for scene in scenes:
        # 평가 라벨은 키째로 없다.
        assert set(scene) == {
            "id",
            "start_sentence_idx",
            "end_sentence_idx",
            "caption",
            "mentioned_tracks",
        }
        assert scene["mentioned_tracks"] == []
        # 캡션은 영어 문장이다.
        assert isinstance(scene["caption"], str)
        assert scene["caption"].isascii()
        assert scene["caption"].strip()


def test_normal_bundle_has_one_unit_float32_vector_of_512_per_scene() -> None:
    vectors = normal_bundle().vectors

    assert list(vectors) == [MUQ_FILE]
    rows = vectors[MUQ_FILE]
    assert [row_id for row_id, _ in rows] == ["s1", "s2", "s3"]
    for _, values in rows:
        assert len(values) == 512
        assert all(type(value) is float and is_float32(value) for value in values)
        assert length(values) == pytest.approx(1.0, abs=1e-6)
    assert len({tuple(values) for _, values in rows}) == 3


def test_normal_bundle_builds_models_files_and_vectors_for_given_models() -> None:
    draft = normal_bundle((("muq-mulan", 512), ("test-model", 4)))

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
        rows = draft.vectors[file]
        assert [row_id for row_id, _ in rows] == ["s1", "s2", "s3"]
        for _, values in rows:
            assert len(values) == dim
            assert length(values) == pytest.approx(1.0, abs=1e-6)
    # 모델이 달라도 바뀌지 않는 부분은 정상 묶음 그대로다.
    plain = normal_bundle()
    assert (draft.sentences, draft.scenes, draft.manifest["book"]) == (
        plain.sentences,
        plain.scenes,
        plain.manifest["book"],
    )


def test_normal_bundle_returns_independent_objects_on_each_call() -> None:
    first = normal_bundle()
    second = normal_bundle()

    first.manifest["book"]["chapters"][1]["first_sentence_idx"] = 9
    first.manifest["files"]["embeddings"]["muq-mulan"] = "other.parquet"
    first.sentences[0]["text"] = "바뀐 문장"
    first.sentences.append({"idx": 10, "is_paragraph_start": False, "text": "더한 문장"})
    first.scenes[1]["mentioned_tracks"].append({"title": "Michelle", "artist": None})
    first.vectors[MUQ_FILE][0][1][0] = 2.0

    assert second.manifest["book"]["chapters"][1]["first_sentence_idx"] == 6
    assert second.manifest["files"]["embeddings"]["muq-mulan"] == MUQ_FILE
    assert second.sentences[0]["text"] != "바뀐 문장"
    assert len(second.sentences) == 10
    assert second.scenes[1]["mentioned_tracks"] == []
    assert second.vectors[MUQ_FILE][0][1][0] != 2.0
    assert second == normal_bundle()


# --- unit_vector ---------------------------------------------------------------


@pytest.mark.parametrize("dim", [1, 4, 512])
def test_unit_vector_is_a_deterministic_unit_length_float32_vector(dim: int) -> None:
    vector = unit_vector(dim, seed=7)

    assert len(vector) == dim
    assert all(type(value) is float and is_float32(value) for value in vector)
    assert length(vector) == pytest.approx(1.0, abs=1e-6)
    again = unit_vector(dim, seed=7)
    assert again == vector
    assert again is not vector


def test_unit_vector_differs_by_seed() -> None:
    assert unit_vector(512, seed=1) != unit_vector(512, seed=2)


# --- normal_book_to_store: 검증을 마친 정상 묶음의 책 ------------------------------


def paragraph(paragraph_idx: int, idxs: Iterable[int]) -> dict[str, Any]:
    """정상 묶음의 문장으로 만든 문단 하나. docs/API.md 4.6절 응답의 paragraphs 항목과 같은 모양.

    문장의 본문은 normal_bundle()의 문장에서 가져온다. 두 도우미가 같은 책을 가리키는지를 본다.
    """
    texts = {sentence["idx"]: sentence["text"] for sentence in normal_bundle().sentences}
    return {
        "paragraph_idx": paragraph_idx,
        "sentences": [{"idx": idx, "text": texts[idx]} for idx in idxs],
    }


def test_normal_book_to_store_is_the_book_and_chapters_of_the_normal_bundle() -> None:
    book = normal_book_to_store()

    assert (book.id, book.title, book.author, book.language) == (
        "sample-novel",
        "견본 소설",
        "견본 작가",
        "ko",
    )
    # 챕터의 마지막 문장 인덱스는 다음 챕터의 첫 문장 바로 앞이고, 마지막 챕터는 마지막 문장(9)이다.
    assert [
        (chapter.chapter_no, chapter.title, chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in book.chapters
    ] == [(1, "제1장", 0, 5), (2, "제2장", 6, 9)]
    # 문단은 is_paragraph_start가 참인 문장(0, 3, 6, 8)에서 시작하고, 문단 번호는 챕터마다 0부터다.
    assert book.chapters[0].content == {
        "paragraphs": [paragraph(0, [0, 1, 2]), paragraph(1, [3, 4, 5])]
    }
    assert book.chapters[1].content == {"paragraphs": [paragraph(0, [6, 7]), paragraph(1, [8, 9])]}


def test_normal_book_to_store_scenes_are_the_scenes_and_vectors_of_the_normal_bundle() -> None:
    book = normal_book_to_store()
    draft = normal_bundle()
    captions = {scene["id"]: scene["caption"] for scene in draft.scenes}
    vectors = dict(draft.vectors[MUQ_FILE])

    assert [
        (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx)
        for scene in book.scenes
    ] == [("s1", 0, 2), ("s2", 4, 5), ("s3", 6, 9)]
    for scene in book.scenes:
        assert scene.caption == captions[scene.external_id]
        # 정상 묶음에는 평가 라벨이 없고, 언급된 곡도 없다.
        assert (scene.valence, scene.arousal, scene.tags, scene.gems) == (None, None, None, None)
        assert scene.mentioned_tracks == ()
        assert dict(scene.embeddings) == {"muq-mulan": vectors[scene.external_id]}
    # 장면마다 벡터가 달라서, 저장된 벡터가 어느 장면의 것인지 가려낼 수 있다.
    assert len({tuple(scene.embeddings["muq-mulan"]) for scene in book.scenes}) == 3


def test_normal_book_to_store_carries_vectors_of_given_models() -> None:
    models = (("muq-mulan", 512), ("test-model", 4))
    book = normal_book_to_store(models)
    test_model_vectors = dict(normal_bundle(models).vectors[TEST_MODEL_FILE])

    for scene in book.scenes:
        assert {name: len(values) for name, values in scene.embeddings.items()} == {
            "muq-mulan": 512,
            "test-model": 4,
        }
        assert scene.embeddings["test-model"] == test_model_vectors[scene.external_id]
    # 모델이 달라도 책의 나머지는 그대로다.
    plain = normal_book_to_store()
    assert (book.id, book.title, book.chapters) == (plain.id, plain.title, plain.chapters)


def test_normal_book_to_store_returns_independent_objects_on_each_call() -> None:
    first = normal_book_to_store()
    second = normal_book_to_store()

    cast(list[Any], first.chapters[0].content["paragraphs"]).clear()
    cast(list[float], first.scenes[0].embeddings["muq-mulan"])[0] = 2.0

    assert second == normal_book_to_store()
    assert second.chapters[0].content["paragraphs"] != []
    assert second.scenes[0].embeddings["muq-mulan"][0] != 2.0


# --- to_read_bundle ------------------------------------------------------------


def test_to_read_bundle_is_read_without_errors_and_numbers_lines_from_1() -> None:
    draft = normal_bundle()

    read = to_read_bundle(draft)

    assert read.manifest_read is True
    assert read.manifest == draft.manifest
    assert list(read.errors) == []
    assert set(read.jsonl_files) == {"sentences.jsonl", "scenes.jsonl"}
    assert list(read.jsonl_files["sentences.jsonl"]) == [
        JsonLine(line_no=line_no, value=sentence)
        for line_no, sentence in enumerate(draft.sentences, start=1)
    ]
    assert [line.line_no for line in read.jsonl_files["sentences.jsonl"]] == list(range(1, 11))
    assert list(read.jsonl_files["scenes.jsonl"]) == [
        JsonLine(line_no=1, value=draft.scenes[0]),
        JsonLine(line_no=2, value=draft.scenes[1]),
        JsonLine(line_no=3, value=draft.scenes[2]),
    ]
    assert set(read.vector_files) == {MUQ_FILE}
    assert list(read.vector_files[MUQ_FILE]) == [
        VectorRow(id=row_id, embedding=values) for row_id, values in draft.vectors[MUQ_FILE]
    ]


def test_to_read_bundle_carries_given_errors() -> None:
    errors = [
        BundleError(file="scenes.jsonl", reason="JSON으로 읽을 수 없습니다.", line_no=2),
        BundleError(file="", reason="zip 파일로 읽을 수 없습니다."),
    ]

    read = to_read_bundle(normal_bundle(), errors=errors)

    assert list(read.errors) == errors


def test_to_read_bundle_names_files_as_written_in_manifest() -> None:
    draft = normal_bundle()
    draft.manifest["files"]["sentences"] = "text.jsonl"
    draft.manifest["files"]["scenes"] = "scene-list.jsonl"

    read = to_read_bundle(draft)

    assert set(read.jsonl_files) == {"text.jsonl", "scene-list.jsonl"}
    assert len(read.jsonl_files["text.jsonl"]) == 10
    assert len(read.jsonl_files["scene-list.jsonl"]) == 3


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(lambda manifest: manifest.pop("files"), id="files-missing"),
        pytest.param(lambda manifest: manifest.update(files=["sentences.jsonl"]), id="files-list"),
        pytest.param(
            lambda manifest: manifest["files"].update(sentences=7, scenes=None), id="names-not-str"
        ),
    ],
)
def test_to_read_bundle_falls_back_to_default_names_when_manifest_has_no_usable_name(
    broken: Callable[[Any], object],
) -> None:
    draft = normal_bundle()
    broken(draft.manifest)

    read = to_read_bundle(draft)

    assert set(read.jsonl_files) == {"sentences.jsonl", "scenes.jsonl"}


def test_to_read_bundle_falls_back_to_default_names_when_manifest_is_not_an_object() -> None:
    draft = normal_bundle()
    draft.manifest = [draft.manifest]

    read = to_read_bundle(draft)

    assert read.manifest == [normal_bundle().manifest]
    assert set(read.jsonl_files) == {"sentences.jsonl", "scenes.jsonl"}


def test_to_read_bundle_is_a_snapshot_not_affected_by_later_changes_to_the_draft() -> None:
    draft = normal_bundle()
    read = to_read_bundle(draft)

    draft.manifest["book"]["title"] = "바뀐 제목"
    draft.sentences[0]["text"] = "바뀐 문장"
    draft.scenes.pop()
    draft.vectors[MUQ_FILE][0][1][0] = 2.0

    assert read == to_read_bundle(normal_bundle())


# --- to_zip_bytes: zip 파일의 바이트 ---------------------------------------------
#
# 어댑터의 테스트가 이 zip을 읽어 "넣은 값 그대로 읽힌다"를 확인한다. 그래서 여기서는 어댑터를 쓰지
# 않고 zipfile, json, pyarrow로 직접 열어 본다.


def zip_entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def jsonl_values(content: bytes) -> list[Any]:
    text = content.decode("utf-8")
    assert text.endswith("\n")
    return [json.loads(line) for line in text.split("\n")[:-1]]


def parquet_table(content: bytes) -> pa.Table:
    return pq.read_table(pa.BufferReader(content))


def test_to_zip_bytes_puts_manifest_jsonl_and_parquet_files_at_the_top() -> None:
    draft = normal_bundle()

    entries = zip_entries(to_zip_bytes(draft))

    assert list(entries) == ["manifest.json", "sentences.jsonl", "scenes.jsonl", MUQ_FILE]
    assert json.loads(entries["manifest.json"].decode("utf-8")) == draft.manifest
    assert jsonl_values(entries["sentences.jsonl"]) == draft.sentences
    assert jsonl_values(entries["scenes.jsonl"]) == draft.scenes
    # 한 줄에 JSON 하나다. 한글은 UTF-8 그대로 담는다.
    sentence_lines = entries["sentences.jsonl"].decode("utf-8").split("\n")
    assert len(sentence_lines) == 11
    assert sentence_lines[0].startswith('{"idx": 0')
    assert "기차가" in sentence_lines[0]


def test_to_zip_bytes_writes_vectors_as_string_ids_and_float32_lists_by_default() -> None:
    draft = normal_bundle()

    table = parquet_table(zip_entries(to_zip_bytes(draft))[MUQ_FILE])

    assert table.column_names == ["id", "embedding"]
    assert table.schema.field("id").type == pa.string()
    assert table.schema.field("embedding").type == pa.list_(pa.float32())
    assert table.column("id").to_pylist() == ["s1", "s2", "s3"]
    assert table.column("embedding").to_pylist() == [v for _, v in draft.vectors[MUQ_FILE]]


def test_to_zip_bytes_writes_float64_lists_when_asked() -> None:
    draft = normal_bundle()

    table = parquet_table(zip_entries(to_zip_bytes(draft, float_type="float64"))[MUQ_FILE])

    assert table.schema.field("embedding").type == pa.list_(pa.float64())
    assert table.column("embedding").to_pylist() == [v for _, v in draft.vectors[MUQ_FILE]]


def test_to_zip_bytes_compresses_entries() -> None:
    """푼 크기와 압축된 크기가 달라야, 압축된 크기로 판정하는 틀린 어댑터를 TC-3.2.3이 걸러 낸다."""
    data = to_zip_bytes(normal_bundle(), extra={"zeros.bin": b"\0" * 100_000})

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
    assert all(info.compress_type == zipfile.ZIP_DEFLATED for info in infos)
    zeros = next(info for info in infos if info.filename == "zeros.bin")
    assert zeros.file_size == 100_000
    assert zeros.compress_size < 1_000


def test_to_zip_bytes_names_files_as_written_in_manifest() -> None:
    draft = normal_bundle()
    draft.manifest["files"]["sentences"] = "lines.jsonl"
    draft.manifest["files"]["scenes"] = "장면.jsonl"
    draft.vectors = {"vectors.bin": draft.vectors[MUQ_FILE]}

    entries = zip_entries(to_zip_bytes(draft))

    assert list(entries) == ["manifest.json", "lines.jsonl", "장면.jsonl", "vectors.bin"]


def test_to_zip_bytes_replaces_or_removes_entries_with_overrides() -> None:
    entries = zip_entries(
        to_zip_bytes(normal_bundle(), overrides={"scenes.jsonl": None, MUQ_FILE: b"\x00\xff"})
    )

    assert list(entries) == ["manifest.json", "sentences.jsonl", MUQ_FILE]
    assert entries[MUQ_FILE] == b"\x00\xff"


def test_to_zip_bytes_adds_entries_with_extra_under_names_as_given() -> None:
    extra = {"../evil.txt": b"a", "/tmp/evil.txt": b"b", "bundle/manifest.json": b"{}"}

    entries = zip_entries(to_zip_bytes(normal_bundle(), extra=extra))

    assert list(entries)[:4] == ["manifest.json", "sentences.jsonl", "scenes.jsonl", MUQ_FILE]
    assert {name: entries[name] for name in list(entries)[4:]} == extra


def test_to_zip_bytes_refuses_overrides_of_absent_entries_and_extra_of_present_ones() -> None:
    """이름을 잘못 적은 바꿔 끼우기가 아무 일도 하지 않은 채 지나가지 않는다."""
    with pytest.raises(KeyError):
        to_zip_bytes(normal_bundle(), overrides={"scene.jsonl": None})
    with pytest.raises(ValueError):
        to_zip_bytes(normal_bundle(), extra={"scenes.jsonl": b""})


def test_to_zip_bytes_refuses_nan_in_json_files() -> None:
    """JSON에는 NaN이 없다. 도우미가 JSON이 아닌 글자를 몰래 쓰지 않는다."""
    draft = normal_bundle()
    draft.scenes[0]["valence"] = math.nan

    with pytest.raises(ValueError):
        to_zip_bytes(draft)


def test_to_zip_bytes_does_not_change_the_draft() -> None:
    draft = normal_bundle()

    to_zip_bytes(draft, overrides={"scenes.jsonl": None}, extra={"x.txt": b"x"})

    assert draft == normal_bundle()


# --- FakeBundleReader ----------------------------------------------------------


async def test_fake_bundle_reader_records_bytes_and_threads_and_returns_given_result() -> None:
    result = to_read_bundle(normal_bundle(), errors=[BundleError(file="", reason="가짜 오류")])
    reader = FakeBundleReader(result)
    loop_thread = threading.get_ident()

    first = reader.read(b"first")
    second = await asyncio.to_thread(reader.read, b"second")

    assert first is result
    assert second is result
    assert reader.received == [b"first", b"second"]
    assert reader.call_count == 2
    # 이벤트 루프의 스레드에서 부른 것과 다른 스레드에서 부른 것을 가려낸다.
    assert reader.thread_ids[0] == loop_thread
    assert reader.thread_ids[1] != loop_thread


def test_fake_bundle_reader_returns_the_normal_bundle_by_default() -> None:
    reader = FakeBundleReader()

    assert reader.read(b"") == to_read_bundle(normal_bundle())
    assert reader.call_count == 1


# --- FakeBookStore -------------------------------------------------------------


def small_book() -> BookToStore:
    return BookToStore(
        id="sample-novel",
        title="견본 소설",
        author=None,
        language="ko",
        chapters=(
            ChapterToStore(
                chapter_no=1,
                title="제1장",
                first_sentence_idx=0,
                last_sentence_idx=0,
                content={
                    "paragraphs": [{"paragraph_idx": 0, "sentences": [{"idx": 0, "text": "문장"}]}]
                },
            ),
        ),
        scenes=(
            SceneToStore(
                external_id="s1",
                start_sentence_idx=0,
                end_sentence_idx=0,
                caption="calm solo piano",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(MentionedTrack(title="Michelle", artist=None),),
                embeddings={"test-model": [1.0, 0.0]},
            ),
        ),
    )


async def test_fake_book_store_lists_registered_models_and_follows_later_changes() -> None:
    store = FakeBookStore()

    first = await store.list_embedding_models()
    first.append(EmbeddingModelInfo(name="from-caller", dim=1))
    store.models = [EmbeddingModelInfo(name="extra-model", dim=4)]
    second = await store.list_embedding_models()

    # 처음 목록은 마이그레이션이 넣은 두 모델이다.
    assert first[:2] == [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    # 돌려준 목록을 고쳐도 가짜의 목록은 그대로이고, 바꾼 목록은 다음 호출부터 나온다.
    assert second == [EmbeddingModelInfo(name="extra-model", dim=4)]
    assert store.calls == ["list_embedding_models", "list_embedding_models"]
    assert store.saved_books == []


async def test_fake_book_store_records_books_and_returns_given_version_no() -> None:
    store = FakeBookStore(version_no=3)
    book = small_book()

    version_no = await store.save_book_version(book)

    assert version_no == 3
    assert store.saved_books == [book]
    assert store.saved_books[0] is book
    assert store.calls == ["save_book_version"]


async def test_fake_book_store_raises_save_error_after_recording_the_book() -> None:
    error = RuntimeError("가짜 저장 실패")
    store = FakeBookStore(save_error=error)

    with pytest.raises(RuntimeError) as caught:
        await store.save_book_version(small_book())

    assert caught.value is error
    assert store.saved_books == [small_book()]
    assert store.calls == ["save_book_version"]


def test_fakes_satisfy_the_ports() -> None:
    """가짜는 포트를 구조적으로 만족한다.

    두 대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    """
    reader: BundleReader = FakeBundleReader()
    store: BookStore = FakeBookStore()

    assert isinstance(reader, FakeBundleReader)
    assert isinstance(store, FakeBookStore)
