"""책 묶음의 테스트가 함께 쓰는 도우미.

- BundleDraft, normal_bundle(): docs/backlog/epic-3/testcase.md 머리의 "정상 묶음"을, 테스트가 한
  곳씩 바꿔 쓸 수 있는 보통의 dict와 list로 만든다.
- to_read_bundle(): 초안을 "오류 없이 읽힌" ReadBundle(app/core/ports.py)로 바꾼다. 검증 로직과
  service의 테스트가 zip 없이 쓴다.
- normal_book_to_store(): 정상 묶음을 검증하고 챕터와 문단으로 묶은 결과인 BookToStore. repository와
  service의 테스트가 쓴다.
- unit_vector(): 길이가 1인 벡터. 같은 인자에는 같은 값을 돌려준다.
- to_zip_bytes(): 초안을 묶음 파일(zip)의 바이트로 바꾼다. 어댑터와 router의 테스트가 쓴다. 벡터
  파일은 pyarrow로 Parquet를 만든다(테스트는 pyarrow를 쓸 수 있다, ADR-046).
- as_read_bundle(), as_zip_bytes(), file_name_in_manifest(): 위의 두 바꾸기가 묶음의 종류와 상관없이
  하는 일. 음악 묶음의 도우미(tests/support/music_bundles.py)도 이것으로 ReadBundle과 zip을 만든다.
- FakeBundleReader, FakeBookStore: BundleReader와 BookStore 포트의 가짜. 받은 것을 기록한다.

어댑터, 검증, service, router, 예시 묶음의 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_bundles.py가 본다.
"""

import copy
import hashlib
import io
import json
import math
import threading
import zipfile
from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import pyarrow as pa
import pyarrow.parquet as pq

from app.core.ports import (
    BookToStore,
    BundleError,
    ChapterToStore,
    EmbeddingModelInfo,
    JsonLine,
    ReadBundle,
    SceneToStore,
    VectorRow,
)
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS

SENTENCES_FILE = "sentences.jsonl"
SCENES_FILE = "scenes.jsonl"


def vector_file_name(model_name: str) -> str:
    """정상 묶음이 그 모델의 장면 벡터를 담는 파일의 이름(docs/AI_CONTRACT.md 4.4절)."""
    return f"scene_embeddings.{model_name}.parquet"


@dataclass
class BundleDraft:
    """테스트가 한 곳씩 바꿔 쓰는 책 묶음의 초안. 바꿀 수 있는 보통의 dict와 list로 되어 있다.

    - manifest: manifest.json의 JSON 값. 보통은 dict이며, 다른 모양으로 바꿔 끼울 수 있다.
    - sentences, scenes: 줄마다의 JSON 값. n번째 항목이 n번째 줄이다.
    - vectors: 벡터 파일의 이름에서 (id, 값들)의 목록으로 간다.
    """

    manifest: Any
    sentences: list[Any]
    scenes: list[Any]
    vectors: dict[str, list[tuple[Any, list[Any]]]]

    @property
    def sentences_file(self) -> str:
        """문장 파일의 이름. manifest의 files.sentences가 문자열이면 그 값, 아니면 기본값이다."""
        return file_name_in_manifest(self.manifest, "sentences", SENTENCES_FILE)

    @property
    def scenes_file(self) -> str:
        """장면 파일의 이름. manifest의 files.scenes가 문자열이면 그 값이고, 아니면 기본값이다."""
        return file_name_in_manifest(self.manifest, "scenes", SCENES_FILE)


def file_name_in_manifest(manifest: Any, key: str, default: str) -> str:
    """manifest의 files[key]가 문자열이면 그 값이고, 아니면(manifest나 files가 객체가 아님, 값이
    문자열이 아님) default다. 초안을 한 곳씩 깨뜨려도 파일을 담을 이름이 정해지게 한다.
    """
    files = manifest.get("files") if isinstance(manifest, dict) else None
    name = files.get(key) if isinstance(files, dict) else None
    return name if isinstance(name, str) else default


# 정상 묶음의 문장. (idx, 문단의 시작인가, 본문). 문단은 idx 0, 3, 6, 8에서 시작한다.
_SENTENCES: tuple[tuple[int, bool, str], ...] = (
    (0, True, "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다."),
    (1, False, "나는 이마를 유리창에 기댄 채 한동안 아무 생각도 하지 않았다."),
    (2, False, "옆자리의 라디오에서 오래된 노래가 작게 흘러나오기 시작했다."),
    (3, True, "다음 역을 알리는 방송이 노래를 잠시 덮었다."),
    (4, False, "맞은편의 아이가 창에 입김을 불어 작은 집을 그렸다."),
    (5, False, "아이의 어머니는 그 그림을 지우지 않고 바라만 보았다."),
    (6, True, "해가 지자 객차의 불빛이 유리창에 우리 얼굴을 비추었다."),
    (7, False, "누군가 짐칸에서 가방을 내리는 소리가 길게 울렸다."),
    (8, True, "종착역이 가까워질수록 사람들은 말이 없어졌다."),
    (9, False, "나는 내릴 준비를 하며 마지막으로 창밖을 보았다."),
)

# 정상 묶음의 장면. (id, 시작 문장 인덱스, 끝 문장 인덱스, 캡션). 문장 3은 어느 장면에도 없다.
_SCENES: tuple[tuple[str, int, int, str], ...] = (
    ("s1", 0, 2, "quiet, contemplative solo piano, slow and gentle"),
    ("s2", 4, 5, "warm acoustic guitar, tender and wistful"),
    ("s3", 6, 9, "tense, dark ambient strings, slow build, uneasy"),
)


def normal_bundle(models: Sequence[tuple[str, int]] = (("muq-mulan", 512),)) -> BundleDraft:
    """testcase.md 머리의 "정상 묶음"을 적힌 값 그대로 만든다. 부를 때마다 새 객체를 돌려준다.

    models는 (모델 이름, 차원)의 목록이다. 그 모델들로 manifest의 embedding_models와
    files.embeddings를 채우고, 모델마다 벡터 파일 하나에 장면마다 길이가 1인 벡터 하나를 담는다.
    벡터의 값은 32비트 실수로 나타낼 수 있는 값이라, 벡터 파일에 32비트로 써도 바뀌지 않는다.
    """
    manifest = {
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
        "embedding_models": [{"name": name, "dim": dim} for name, dim in models],
        "files": {
            "sentences": SENTENCES_FILE,
            "scenes": SCENES_FILE,
            "embeddings": {name: vector_file_name(name) for name, _ in models},
        },
    }
    sentences: list[Any] = [
        {"idx": idx, "is_paragraph_start": starts, "text": text} for idx, starts, text in _SENTENCES
    ]
    scenes: list[Any] = [
        {
            "id": scene_id,
            "start_sentence_idx": start,
            "end_sentence_idx": end,
            "caption": caption,
            "mentioned_tracks": [],
        }
        for scene_id, start, end, caption in _SCENES
    ]
    vectors: dict[str, list[tuple[Any, list[Any]]]] = {
        vector_file_name(name): [
            (scene_id, unit_vector(dim, seed=1000 * model_no + scene_no))
            for scene_no, (scene_id, _, _, _) in enumerate(_SCENES)
        ]
        for model_no, (name, dim) in enumerate(models)
    }
    return BundleDraft(manifest=manifest, sentences=sentences, scenes=scenes, vectors=vectors)


def normal_book_to_store(models: Sequence[tuple[str, int]] = (("muq-mulan", 512),)) -> BookToStore:
    """정상 묶음(normal_bundle())을 검증하고 챕터와 문단으로 묶은 책. 부를 때마다 새 객체다.

    검증 로직과 service가 정상 묶음에서 만들어 저장소에 넘겨야 하는 값이다.

    - 챕터는 (1, 제1장, 0~5)와 (2, 제2장, 6~9)다. content는 {"paragraphs": [...]}이며, 문단은
      is_paragraph_start가 참인 문장에서 시작하고 문단의 번호는 챕터마다 0부터 센다(docs/API.md
      4.6절).
    - 장면은 s1, s2, s3이며 평가 라벨과 언급된 곡이 없다. 벡터는 같은 models로 만든
      normal_bundle()의 벡터와 같은 값이다.
    """
    chapters = (
        _chapter_to_store(1, "제1장", 0, 5),
        _chapter_to_store(2, "제2장", 6, 9),
    )
    scenes = tuple(
        SceneToStore(
            external_id=scene_id,
            start_sentence_idx=start,
            end_sentence_idx=end,
            caption=caption,
            valence=None,
            arousal=None,
            tags=None,
            gems=None,
            mentioned_tracks=(),
            embeddings={
                name: unit_vector(dim, seed=1000 * model_no + scene_no)
                for model_no, (name, dim) in enumerate(models)
            },
        )
        for scene_no, (scene_id, start, end, caption) in enumerate(_SCENES)
    )
    return BookToStore(
        id="sample-novel",
        title="견본 소설",
        author="견본 작가",
        language="ko",
        chapters=chapters,
        scenes=scenes,
    )


def _chapter_to_store(chapter_no: int, title: str, first: int, last: int) -> ChapterToStore:
    """정상 묶음의 문장 first~last로 만든 챕터. 문단은 문단의 시작 표시에서 나뉜다."""
    paragraphs: list[dict[str, Any]] = []
    for idx, starts, text in _SENTENCES[first : last + 1]:
        if starts or not paragraphs:
            paragraphs.append({"paragraph_idx": len(paragraphs), "sentences": []})
        paragraphs[-1]["sentences"].append({"idx": idx, "text": text})
    return ChapterToStore(
        chapter_no=chapter_no,
        title=title,
        first_sentence_idx=first,
        last_sentence_idx=last,
        content={"paragraphs": paragraphs},
    )


def unit_vector(dim: int, seed: int) -> list[float]:
    """길이가 1인 dim차원 벡터. 같은 인자에는 같은 값을, 부를 때마다 새 목록으로 돌려준다.

    값은 (seed, 자리)의 해시로 정하므로 난수 모듈에 기대지 않는다. 검증의 테스트가 난수 모듈을
    부르면 실패하는 가짜로 바꿔도 이 함수는 영향을 받지 않는다. 값은 32비트 실수로 반올림한 값이며,
    반올림 뒤의 길이는 1과 1e-6 안에서 같다.
    """
    values = [_hash_to_unit_interval(f"{seed}:{position}") for position in range(dim)]
    norm = math.sqrt(math.fsum(value * value for value in values))
    return array("f", [value / norm for value in values]).tolist()


def _hash_to_unit_interval(key: str) -> float:
    """key의 SHA-256에서 -1 이상 1 미만의 실수 하나를 만든다."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**63 - 1.0


def to_read_bundle(draft: BundleDraft, *, errors: Sequence[BundleError] = ()) -> ReadBundle:
    """초안을 "오류 없이 읽힌" ReadBundle로 바꾼다.

    - sentences와 scenes의 n번째 항목은 line_no n이다. 두 파일의 이름은 draft.sentences_file과
      draft.scenes_file이고, 벡터 파일의 이름은 draft.vectors의 키 그대로다.
    - errors를 넘기면 그대로 담는다.
    - 초안을 깊이 복사해 담으므로, 만든 뒤에 초안을 바꿔도 ReadBundle은 바뀌지 않는다.
    """
    return as_read_bundle(
        draft.manifest,
        {draft.sentences_file: draft.sentences, draft.scenes_file: draft.scenes},
        draft.vectors,
        errors=errors,
    )


def as_read_bundle(
    manifest: Any,
    jsonl_files: Mapping[str, list[Any]],
    vectors: Mapping[str, list[tuple[Any, list[Any]]]],
    *,
    errors: Sequence[BundleError] = (),
) -> ReadBundle:
    """manifest, JSONL 파일들, 벡터 파일들을 "오류 없이 읽힌" ReadBundle로 바꾼다.

    - jsonl_files는 파일 이름에서 줄마다의 JSON 값으로 간다. n번째 항목이 line_no n이다. 같은
      이름이 둘이면 dict처럼 뒤의 것이다.
    - vectors는 파일 이름에서 (id, 값들)의 목록으로 간다.
    - errors를 넘기면 그대로 담는다.
    - 깊이 복사해 담으므로, 만든 뒤에 넘긴 값을 바꿔도 ReadBundle은 바뀌지 않는다.
    """
    return ReadBundle(
        manifest_read=True,
        manifest=copy.deepcopy(manifest),
        jsonl_files={name: _json_lines(values) for name, values in jsonl_files.items()},
        vector_files={
            name: [
                VectorRow(id=copy.deepcopy(row_id), embedding=copy.deepcopy(values))
                for row_id, values in rows
            ]
            for name, rows in vectors.items()
        },
        errors=list(errors),
    )


def _json_lines(values: list[Any]) -> list[JsonLine]:
    return [
        JsonLine(line_no=line_no, value=copy.deepcopy(value))
        for line_no, value in enumerate(values, start=1)
    ]


MANIFEST_FILE = "manifest.json"


def to_zip_bytes(
    draft: BundleDraft,
    *,
    float_type: Literal["float32", "float64"] = "float32",
    overrides: Mapping[str, bytes | None] | None = None,
    extra: Mapping[str, bytes] | None = None,
) -> bytes:
    """초안을 묶음 파일(zip)의 바이트로 만든다. 항목은 모두 zip의 최상위에 압축(deflate)해서 담는다.

    - manifest.json: draft.manifest의 JSON. 한글은 UTF-8 그대로 쓴다.
    - draft.sentences_file, draft.scenes_file: 줄마다 JSON 하나를 쓰고 줄마다 `\n`으로 끝낸다.
    - draft.vectors의 키마다 Parquet 하나. id 열은 문자열, embedding 열은 float_type의 목록이다.

    한 곳을 깨뜨린 묶음은 아래 둘로 만든다. 이름을 잘못 적으면 아무 일도 하지 않고 지나가지 않도록,
    없는 항목을 overrides에 적거나 있는 항목을 extra에 적으면 실패한다.

    - overrides: 위 항목의 바이트를 바꿔 끼운다. 값이 None이면 그 항목을 뺀다.
    - extra: 위 항목 뒤에 항목을 더한다. 이름은 적힌 그대로 쓴다(`../evil.txt`, 폴더 안의 이름 등).

    JSON에 쓸 수 없는 값(NaN, 무한대)이 초안에 있으면 ValueError다. JSON이 아닌 글자를 몰래 쓰지
    않기 위해서다. 초안은 바꾸지 않는다.
    """
    return as_zip_bytes(
        draft.manifest,
        {draft.sentences_file: draft.sentences, draft.scenes_file: draft.scenes},
        draft.vectors,
        float_type=float_type,
        overrides=overrides,
        extra=extra,
    )


def as_zip_bytes(
    manifest: Any,
    jsonl_files: Mapping[str, list[Any]],
    vectors: Mapping[str, list[tuple[Any, list[Any]]]],
    *,
    float_type: Literal["float32", "float64"] = "float32",
    overrides: Mapping[str, bytes | None] | None = None,
    extra: Mapping[str, bytes] | None = None,
) -> bytes:
    """manifest, JSONL 파일들, 벡터 파일들을 묶음 파일(zip)의 바이트로 만든다.

    항목은 manifest.json, jsonl_files의 순서, vectors의 순서로 zip의 최상위에 deflate로 담는다.
    JSONL 파일은 줄마다 JSON 하나를 쓰고 줄마다 `\n`으로 끝낸다. 벡터 파일은 Parquet이며 id 열은
    문자열, embedding 열은 float_type의 목록이다. overrides와 extra, JSON에 쓸 수 없는 값의 처리는
    to_zip_bytes()와 같다. 넘긴 값은 바꾸지 않는다.
    """
    entries: dict[str, bytes] = {MANIFEST_FILE: _json_bytes(manifest)}
    for name, values in jsonl_files.items():
        entries[name] = _jsonl_bytes(values)
    arrow_float = pa.float32() if float_type == "float32" else pa.float64()
    for name, rows in vectors.items():
        entries[name] = _parquet_bytes(rows, arrow_float)
    for name, content in (overrides or {}).items():
        if name not in entries:
            raise KeyError(f"바꿔 끼울 항목이 묶음에 없다: {name}")
        if content is None:
            del entries[name]
        else:
            entries[name] = content
    for name, content in (extra or {}).items():
        if name in entries:
            raise ValueError(f"더할 항목이 이미 묶음에 있다: {name}")
        entries[name] = content

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _jsonl_bytes(values: list[Any]) -> bytes:
    return b"".join(_json_bytes(value) + b"\n" for value in values)


def _parquet_bytes(rows: list[tuple[Any, list[Any]]], arrow_float: pa.DataType) -> bytes:
    table = pa.table(
        {
            "id": pa.array([row_id for row_id, _ in rows], pa.string()),
            "embedding": pa.array([values for _, values in rows], pa.list_(arrow_float)),
        }
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    return sink.getvalue().to_pybytes()


class FakeBundleReader:
    """BundleReader의 가짜. 정해 둔 ReadBundle을 돌려준다.

    - result: read가 돌려주는 값. 주지 않으면 정상 묶음을 읽은 것이다. 테스트 중간에 바꿔도 된다.
    - received: 불릴 때마다 받은 바이트. call_count는 그 수다.
    - thread_ids: 불린 스레드의 식별자(threading.get_ident()). service가 read를 이벤트 루프의
      스레드가 아닌 곳에서 돌리는지를 이것으로 본다.

    실제 어댑터처럼 예외를 던지지 않는다.
    """

    def __init__(self, result: ReadBundle | None = None) -> None:
        self.result = to_read_bundle(normal_bundle()) if result is None else result
        self.received: list[bytes] = []
        self.thread_ids: list[int] = []

    @property
    def call_count(self) -> int:
        return len(self.received)

    def read(self, data: bytes) -> ReadBundle:
        self.received.append(data)
        self.thread_ids.append(threading.get_ident())
        return self.result


# 마이그레이션이 embedding_models에 넣는 모델. FakeBookStore가 처음 돌려주는 목록이다.
SEEDED_MODELS: tuple[EmbeddingModelInfo, ...] = tuple(
    EmbeddingModelInfo(name=name, dim=dim) for name, dim in SEEDED_EMBEDDING_MODELS
)


class FakeBookStore:
    """BookStore의 가짜. 데이터베이스에 닿지 않는다.

    - models: list_embedding_models가 돌려주는 모델. 처음에는 마이그레이션이 넣은 두 모델이다.
      테스트 중간에 바꾸면 다음 호출부터 바뀐 목록을 돌려준다. 호출마다 새 목록으로 돌려주므로,
      돌려받은 목록을 고쳐도 가짜의 목록은 바뀌지 않는다.
    - version_no: save_book_version이 돌려주는 버전 번호.
    - save_error: 있으면 save_book_version이 책을 기록한 뒤 그 예외를 던진다.
    - calls: 불린 메서드의 이름을 부른 순서대로 남긴다.
    - saved_books: save_book_version이 받은 책을 받은 순서대로 남긴다. 예외를 던진 호출의 책도
      남는다. "저장하지 않았다"는 saved_books == []로 확인한다.
    """

    def __init__(
        self,
        models: Sequence[EmbeddingModelInfo] = SEEDED_MODELS,
        *,
        version_no: int = 1,
        save_error: Exception | None = None,
    ) -> None:
        self.models: list[EmbeddingModelInfo] = list(models)
        self.version_no = version_no
        self.save_error = save_error
        self.calls: list[str] = []
        self.saved_books: list[BookToStore] = []

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        self.calls.append("list_embedding_models")
        return list(self.models)

    async def save_book_version(self, book: BookToStore) -> int:
        self.calls.append("save_book_version")
        self.saved_books.append(book)
        if self.save_error is not None:
            raise self.save_error
        return self.version_no
