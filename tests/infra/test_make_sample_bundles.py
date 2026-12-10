"""`scripts/make_sample_bundles.py`의 테스트 (E3 S3.6, TC-3.6.1부터 TC-3.6.5).

- TC-3.6.1: 만든 zip을 백엔드의 어댑터(ZipBundleReader)로 읽고 `test-random`(512)을 등록된
  모델로 넘겨 검증(validate_book_bundle)하면 읽기의 오류, 검증의 오류, 무시한 필드, 정규화한 벡터가
  모두 없다.
  스크립트가 도는 동안 소켓을 열면 실패한다.
- TC-3.6.2: 같은 입력으로 서로 다른 폴더에 두 번 돌리면 같은 책의 zip이 바이트까지 같다. 두 번의
  실행은 서로 다른 프로세스에서, 서로 다른 해시 시드(PYTHONHASHSEED)와 서로 다른 가짜 시각으로 돈다.
  같은 프로세스에서 두 번 돌리면 `hash(책 ID)`를 시드로 써도 같은 값이 나오고, 시각을 바꾸지 않으면
  같은 초 안에 끝난 두 실행의 시각이 같아서 틀린 구현이 초록이 되기 때문이다. 서로 다른 책의 벡터는
  다르다.
- TC-3.6.3: 만든 묶음의 내용을 입력과 견준다. 문단과 챕터의 경계는 묶음이 아니라 입력에서 계산한다.
- TC-3.6.4: 입력 파일이 없으면 README의 절 이름을 알리고 0이 아닌 코드로 끝나며, 파일을 만들지
  않는다.
- TC-3.6.5(integration): 만든 묶음 하나를 관리자의 쿠키로 두 번 올리면 버전 1과 2로 적재된다.
- TC-6.1.10(E6 S6.1): 언급된 곡 가운데 `Gymnopédies: No. 1`과 `Clair de lune`의 항목에만 사람이
  고른 Spotify 트랙 ID가 받은 값 그대로 있고(D-68), 검증을 마친 곡의 쌍도 그 값이다.

입력은 테스트 안에서 만든다. 책이 둘이고, 책마다 챕터가 둘 이상이며, 챕터마다 문단이 여섯 개
이상이다. 문단마다 문장의 수를 다르게 두어, 장면을 문장의 수로 자르면 문단의 중간에서 끊기게 한다.
입력에는 프론트엔드의 본문 파일에 있을 법한, 규격에 없는 필드도 넣는다. 스크립트가 그것을 묶음에
옮기면 TC-3.6.1의 무시한 필드로 드러난다. 실제 견본의 본문 파일(samples/books.json)과 네트워크에는
기대지 않는다.

기대값은 스크립트의 상수를 가져오지 않고 testcase.md와 AI_CONTRACT.md에 적힌 값을 그대로 적는다.
스크립트의 상수가 틀렸을 때 테스트가 같이 틀리지 않게 하기 위해서다.
"""

import ast
import json
import math
import os
import re
import socket
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.adapters.bundle import ZipBundleReader
from app.admin.validation import validate_book_bundle
from app.core.ports import EmbeddingModelInfo, StreamingTrackRef
from app.main import create_app
from scripts.make_sample_bundles import main
from tests.admin.test_router_integration import add_admin_login, upload
from tests.support.settings import SETTING_ENV_NAMES
from tests.support.streaming import ID1, ID2

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "make_sample_bundles.py"

README_SECTION = "예시 묶음 만들고 올리기"
TEST_RANDOM = {"name": "test-random", "dim": 512}
VECTOR_FILE = "scene_embeddings.test-random.parquet"
ZIP_NAMES = ["manifest.json", "sentences.jsonl", "scenes.jsonl", VECTOR_FILE]
LABEL_KEYS = ("valence", "arousal", "tags", "gems")
GEMS_VALUES = frozenset(
    {
        "wonder",
        "transcendence",
        "tenderness",
        "nostalgia",
        "peacefulness",
        "power",
        "joyful_activation",
        "tension",
        "sadness",
    }
)
# 백엔드가 길이가 1이 아니라고 보는 기준(docs/AI_CONTRACT.md 2절).
NORM_TOLERANCE = 0.001
# 백엔드의 기본 상한(docs/CONFIGURATION.md 3.6절)과 같은 100MB.
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024

# 책마다 챕터마다 문단의 문장 수. 책이 둘이고, 챕터가 둘 이상이며, 챕터마다 문단이 여섯 개 이상이다.
PARAGRAPH_SIZES: dict[str, list[list[int]]] = {
    "book-alpha": [[1, 3, 2, 4, 1, 2, 3], [2, 1, 1, 3, 2, 2]],
    "book-beta": [[3, 1, 2, 2, 1, 4], [1, 2, 3, 1, 2, 1, 2, 2], [2, 2, 1, 1, 3, 1]],
}
BOOK_IDS = sorted(PARAGRAPH_SIZES)


def sentence_text(book_id: str, chapter_no: int, paragraph_no: int, sentence_no: int) -> str:
    return f"{book_id}의 {chapter_no}장 {paragraph_no}문단 {sentence_no}번째 문장이다."


def sample_books() -> list[dict[str, Any]]:
    """테스트의 입력. 프론트엔드의 목이 쓰는 본문 파일과 같은 모양이다.

    book-beta는 저자가 null이다. cover와 챕터의 id는 규격에 없는 필드다.
    """
    books: list[dict[str, Any]] = []
    for book_id, chapters in PARAGRAPH_SIZES.items():
        books.append(
            {
                "id": book_id,
                "title": f"{book_id} 이야기",
                "author": "견본 작가" if book_id == "book-alpha" else None,
                "language": "ko",
                "cover": f"{book_id}.png",
                "chapters": [
                    {
                        "id": f"{book_id}-{chapter_no}",
                        "title": f"제{chapter_no}장",
                        "paragraphs": [
                            [
                                sentence_text(book_id, chapter_no, paragraph_no, sentence_no)
                                for sentence_no in range(1, size + 1)
                            ]
                            for paragraph_no, size in enumerate(sizes, start=1)
                        ],
                    }
                    for chapter_no, sizes in enumerate(chapters, start=1)
                ],
            }
        )
    return books


def write_input(directory: Path, books: object) -> Path:
    path = directory / "books.json"
    path.write_text(json.dumps(books, ensure_ascii=False), encoding="utf-8")
    return path


def run(input_path: Path, output_dir: Path) -> int:
    return main(["--input", str(input_path), "--output-dir", str(output_dir)])


def files_in(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir()) if directory.exists() else []


@pytest.fixture
def no_setting_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """설정 클래스가 읽는 환경변수를 모두 지운다. 스크립트는 DATABASE_URL 없이 돌아야 한다."""
    for name in SETTING_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def made(tmp_path: Path, no_setting_env: None) -> Path:
    """sample_books()로 묶음을 만든 출력 폴더."""
    output_dir = tmp_path / "out"
    assert run(write_input(tmp_path, sample_books()), output_dir) == 0
    return output_dir


# --- 묶음을 직접 읽기 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Unzipped:
    names: list[str]
    manifest: dict[str, Any]
    sentences: list[dict[str, Any]]
    scenes: list[dict[str, Any]]
    vector_ids: list[str]
    vectors: list[list[float]]
    embedding_type: pa.DataType


def jsonl(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8")
    assert text.endswith("\n")
    return [json.loads(line) for line in text.split("\n")[:-1]]


def unzip(path: Path) -> Unzipped:
    """어댑터를 거치지 않고 zip을 직접 연다. 어댑터가 틀려도 이 테스트가 같이 틀리지 않게 한다."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        contents = {name: archive.read(name) for name in names}
    table = pq.read_table(pa.BufferReader(contents[VECTOR_FILE]))
    return Unzipped(
        names=names,
        manifest=json.loads(contents["manifest.json"].decode("utf-8")),
        sentences=jsonl(contents["sentences.jsonl"]),
        scenes=jsonl(contents["scenes.jsonl"]),
        vector_ids=table.column("id").to_pylist(),
        vectors=table.column("embedding").to_pylist(),
        embedding_type=table.schema.field("embedding").type,
    )


# --- 입력에서 계산한 기대값 ---------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    """입력 한 권의 문장과 경계. 문장 인덱스는 책 전체에서 0부터 센다."""

    texts: list[str]
    paragraph_firsts: list[int]
    paragraph_lasts: list[int]
    chapter_ranges: list[tuple[int, int]]


def layout_of(book: dict[str, Any]) -> Layout:
    texts: list[str] = []
    firsts: list[int] = []
    lasts: list[int] = []
    chapters: list[tuple[int, int]] = []
    for chapter in book["chapters"]:
        chapter_first = len(texts)
        for paragraph in chapter["paragraphs"]:
            firsts.append(len(texts))
            texts.extend(paragraph)
            lasts.append(len(texts) - 1)
        chapters.append((chapter_first, len(texts) - 1))
    return Layout(texts, firsts, lasts, chapters)


def chapter_of(layout: Layout, idx: int) -> int:
    [chapter] = [n for n, (first, last) in enumerate(layout.chapter_ranges) if first <= idx <= last]
    return chapter


def has_labels(scene: dict[str, Any]) -> bool:
    return any(scene.get(key) is not None for key in LABEL_KEYS)


# --- TC-3.6.1 -----------------------------------------------------------------------------


def test_만든_묶음은_백엔드의_검증을_그대로_통과하고_네트워크를_쓰지_않는다(
    tmp_path: Path, no_setting_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.6.1."""
    input_path = write_input(tmp_path, sample_books())
    output_dir = tmp_path / "out"
    opened: list[tuple[object, ...]] = []

    def refuse_socket(*args: object, **kwargs: object) -> None:
        opened.append(args)
        raise AssertionError("스크립트가 소켓을 열었다")

    with monkeypatch.context() as patch:
        patch.setattr(socket, "socket", refuse_socket)
        code = run(input_path, output_dir)

    assert code == 0
    assert opened == []
    assert files_in(output_dir) == [f"{book_id}.zip" for book_id in BOOK_IDS]
    reader = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES)
    for book_id in BOOK_IDS:
        bundle = reader.read((output_dir / f"{book_id}.zip").read_bytes())
        assert bundle.manifest_read
        assert bundle.errors == []
        result = validate_book_bundle(
            bundle,
            registered_models=[EmbeddingModelInfo(name="test-random", dim=512)],
            accepted_schema_version_no=1,
        )
        assert result.errors == ()
        assert result.ignored_fields == ()
        assert result.normalized_embeddings == ()
        assert result.book is not None
        assert result.book.id == book_id


def test_스크립트는_app과_네트워크와_데이터베이스와_pandas_numpy를_import하지_않는다() -> None:
    """스크립트는 규격만 보고 묶음을 만든다.

    검증 로직을 가져다 쓰면 검증이 틀렸을 때 스크립트도 같이 틀린다. 설정, 네트워크, 데이터베이스에
    닿지 않으며, pandas와 numpy를 쓰지 않는다(ADR-046).
    """
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "상대 import를 쓰지 않는다"
            assert node.module is not None
            imported.add(node.module.split(".")[0])
    allowed = {
        "argparse",
        "collections",
        "dataclasses",
        "hashlib",
        "io",
        "json",
        "math",
        "pathlib",
        "pyarrow",
        "re",
        "struct",
        "sys",
        "typing",
        "zipfile",
    }
    assert imported <= allowed, imported - allowed


# --- TC-3.6.2 -----------------------------------------------------------------------------

# 시각을 읽는 함수를 FAKE_EPOCH부터 흐르는 가짜로 바꾼다. 스크립트를 import하기 전에 바꾸므로,
# `from time import time`이나 `from datetime import datetime`으로 가져간 이름도 가짜를 가리킨다.
# zipfile은 이름으로 항목을 쓸 때 time.localtime(time.time())을 부르므로 그것도 가짜를 본다.
CLOCK_PATCH = """
import datetime
import os
import sys
import time

_EPOCH = float(os.environ["FAKE_EPOCH"])
_START = time.monotonic()
_real_localtime = time.localtime
_real_gmtime = time.gmtime
_RealDateTime = datetime.datetime
_RealDate = datetime.date


def _now():
    return _EPOCH + (time.monotonic() - _START)


time.time = _now
time.time_ns = lambda: int(_now() * 1_000_000_000)
time.localtime = lambda secs=None: _real_localtime(_now() if secs is None else secs)
time.gmtime = lambda secs=None: _real_gmtime(_now() if secs is None else secs)


class _FakeDateTime(_RealDateTime):
    @classmethod
    def now(cls, tz=None):
        return _RealDateTime.fromtimestamp(_now(), tz)

    @classmethod
    def utcnow(cls):
        return _RealDateTime.fromtimestamp(_now(), datetime.UTC).replace(tzinfo=None)

    @classmethod
    def today(cls):
        return cls.now()


class _FakeDate(_RealDate):
    @classmethod
    def today(cls):
        return _RealDate.fromtimestamp(_now())


datetime.datetime = _FakeDateTime
datetime.date = _FakeDate
"""

RUN_SCRIPT = (
    CLOCK_PATCH
    + """
from scripts.make_sample_bundles import main

sys.exit(main(sys.argv[1:]))
"""
)

CLOCK_PROBE = (
    CLOCK_PATCH
    + """
import io
import json
import zipfile
from datetime import datetime as imported_datetime
from time import time as imported_time

buffer = io.BytesIO()
with zipfile.ZipFile(buffer, "w") as archive:
    archive.writestr("a.txt", b"x")
print(json.dumps({
    "time": time.time(),
    "imported_time": imported_time(),
    "time_ns": time.time_ns(),
    "now_year": datetime.datetime.now(datetime.UTC).year,
    "imported_now_year": imported_datetime.now().year,
    "today_year": datetime.date.today().year,
    "zip_year": archive.infolist()[0].date_time[0],
}))
"""
)

# 2001년 7월과 2031년 6월의 한가운데. 시간대가 달라도 연도가 바뀌지 않는다.
EPOCH_2001 = 994_000_000
EPOCH_2031 = 1_940_000_000


def subprocess_env(*, epoch: int, hash_seed: str) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name not in SETTING_ENV_NAMES}
    env["FAKE_EPOCH"] = str(epoch)
    env["PYTHONHASHSEED"] = hash_seed
    return env


def run_in_subprocess(
    code: str, args: list[str], *, epoch: int, hash_seed: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=REPO_ROOT,
        env=subprocess_env(epoch=epoch, hash_seed=hash_seed),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(("epoch", "year"), [(EPOCH_2001, 2001), (EPOCH_2031, 2031)])
def test_가짜_시각은_time과_datetime과_zipfile에_닿는다(epoch: int, year: int) -> None:
    """TC-3.6.2의 가짜 시각이 시각을 읽는 흔한 방법을 모두 바꾸는지 확인한다.

    가짜가 닿지 않는 방법이 있으면, 그 방법으로 만든 시각을 묶음에 넣는 틀린 구현이 TC-3.6.2를
    통과한다.
    """
    completed = run_in_subprocess(CLOCK_PROBE, [], epoch=epoch, hash_seed="0")

    assert completed.returncode == 0, completed.stderr
    probe = json.loads(completed.stdout)
    assert abs(probe["time"] - epoch) < 60
    assert abs(probe["imported_time"] - epoch) < 60
    assert abs(probe["time_ns"] / 1e9 - epoch) < 60
    assert probe["now_year"] == year
    assert probe["imported_now_year"] == year
    assert probe["today_year"] == year
    assert probe["zip_year"] == year


def test_같은_입력에서는_바이트까지_같은_zip이_나오고_책마다_벡터가_다르다(tmp_path: Path) -> None:
    """TC-3.6.2."""
    input_path = write_input(tmp_path, sample_books())
    first, second = tmp_path / "first", tmp_path / "second"
    for output_dir, epoch, hash_seed in ((first, EPOCH_2001, "1"), (second, EPOCH_2031, "2")):
        completed = run_in_subprocess(
            RUN_SCRIPT,
            ["--input", str(input_path), "--output-dir", str(output_dir)],
            epoch=epoch,
            hash_seed=hash_seed,
        )
        assert completed.returncode == 0, completed.stderr

    names = [f"{book_id}.zip" for book_id in BOOK_IDS]
    assert files_in(first) == names
    assert files_in(second) == names
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name

    alpha, beta = (unzip(first / f"{book_id}.zip").vectors for book_id in BOOK_IDS)
    assert all(a != b for a in alpha for b in beta)


# --- TC-3.6.3 -----------------------------------------------------------------------------


@pytest.mark.parametrize("book", sample_books(), ids=lambda book: book["id"])
def test_만든_묶음의_내용은_입력과_규칙을_따른다(made: Path, book: dict[str, Any]) -> None:
    """TC-3.6.3."""
    bundle = unzip(made / f"{book['id']}.zip")
    layout = layout_of(book)

    # 파일과 manifest.json. 모델은 test-random(512) 하나뿐이고 muq-mulan의 이름은 어디에도 없다.
    assert bundle.names == ZIP_NAMES
    manifest = bundle.manifest
    assert set(manifest) == {
        "bundle_type",
        "schema_version_no",
        "created_at",
        "book",
        "embedding_models",
        "files",
    }
    assert manifest["bundle_type"] == "book"
    assert manifest["schema_version_no"] == 1
    assert isinstance(manifest["created_at"], str)
    assert manifest["embedding_models"] == [TEST_RANDOM]
    assert manifest["files"] == {
        "sentences": "sentences.jsonl",
        "scenes": "scenes.jsonl",
        "embeddings": {"test-random": VECTOR_FILE},
    }

    # 책의 정보와 챕터. first_sentence_idx는 입력의 챕터 경계다.
    assert manifest["book"] == {
        "id": book["id"],
        "title": book["title"],
        "author": book["author"],
        "language": book["language"],
        "chapters": [
            {"chapter_no": n, "title": chapter["title"], "first_sentence_idx": first}
            for n, (chapter, (first, _)) in enumerate(
                zip(book["chapters"], layout.chapter_ranges, strict=True), start=1
            )
        ],
    }

    # 문장. 수와 순서와 본문이 입력 그대로이고, 문단의 시작은 입력의 문단이 시작하는 문장뿐이다.
    sentences = bundle.sentences
    assert [list(sentence) for sentence in sentences] == [
        ["idx", "is_paragraph_start", "text"]
    ] * len(layout.texts)
    assert [sentence["text"] for sentence in sentences] == layout.texts
    assert [sentence["idx"] for sentence in sentences] == list(range(len(layout.texts)))
    starts = {sentence["idx"] for sentence in sentences if sentence["is_paragraph_start"] is True}
    assert starts == set(layout.paragraph_firsts)
    assert all(isinstance(sentence["is_paragraph_start"], bool) for sentence in sentences)

    # 장면. 문단의 첫 문장에서 시작해 문단의 마지막 문장에서 끝나고, 챕터를 넘지 않으며, 서로
    # 겹치지 않는다.
    scenes = bundle.scenes
    covered: set[int] = set()
    previous_end = -1
    for scene in scenes:
        start, end = scene["start_sentence_idx"], scene["end_sentence_idx"]
        assert start in layout.paragraph_firsts, scene["id"]
        assert end in layout.paragraph_lasts, scene["id"]
        assert start <= end
        assert chapter_of(layout, start) == chapter_of(layout, end), scene["id"]
        assert start > previous_end, scene["id"]
        previous_end = end
        covered.update(range(start, end + 1))
    assert len({scene["id"] for scene in scenes}) == len(scenes)
    assert set(range(len(layout.texts))) - covered, "장면에 속하지 않는 문장이 없다"

    # 장면의 종류. 언급된 곡이 있는 장면, 평가 라벨이 있는 장면, 둘 다 없는 장면이 하나 이상씩이다.
    assert any(scene["mentioned_tracks"] for scene in scenes)
    assert any(has_labels(scene) for scene in scenes)
    assert any(not scene["mentioned_tracks"] and not has_labels(scene) for scene in scenes)

    # 자리 채움의 값은 AI_CONTRACT.md의 규칙을 지킨다. 캡션은 영어이고 본문을 담지 않는다.
    for scene in scenes:
        assert isinstance(scene["caption"], str)
        assert scene["caption"].isascii()
        assert not any(text in scene["caption"] for text in layout.texts)
        for track in scene["mentioned_tracks"]:
            assert isinstance(track["title"], str)
            assert track["title"]
            assert track.get("artist") is None or isinstance(track["artist"], str)
        for key in ("valence", "arousal"):
            if scene.get(key) is not None:
                assert -1 <= scene[key] <= 1
        if scene.get("tags") is not None:
            assert scene["tags"]
            assert all(isinstance(tag, str) for tag in scene["tags"])
        if scene.get("gems") is not None:
            assert scene["gems"]
            assert set(scene["gems"]) <= GEMS_VALUES
            assert len(set(scene["gems"])) == len(scene["gems"])

    # 벡터. 장면마다 하나씩, 32비트 실수 512개이고 길이가 1이다.
    assert bundle.vector_ids == [scene["id"] for scene in scenes]
    assert bundle.embedding_type == pa.list_(pa.float32())
    for vector in bundle.vectors:
        assert len(vector) == 512
        assert abs(math.hypot(*vector) - 1) <= NORM_TOLERANCE


def short_book(book_id: str, chapters: list[list[list[str]]]) -> dict[str, Any]:
    """문단이 모두 넷뿐인 짧은 책. chapters는 챕터마다 문단의 목록이다."""
    return {
        "id": book_id,
        "title": "짧은 이야기",
        "author": None,
        "language": "ko",
        "chapters": [
            {"title": f"제{chapter_no}장", "paragraphs": paragraphs}
            for chapter_no, paragraphs in enumerate(chapters, start=1)
        ],
    }


# 문단이 넷인 책의 세 모양. 챕터가 여럿이면 챕터마다 첫 문단을 빼고는 장면이 셋이 되지 않는다
# (2차 리뷰 BEH-2).
SHORT_BOOKS = [
    pytest.param(
        short_book("book-short", [[["가."], ["나."], ["다.", "라."], ["마."]]]), id="one-chapter"
    ),
    pytest.param(
        short_book("book-short-two", [[["가."], ["나."]], [["다.", "라."], ["마."]]]),
        id="two-chapters-of-two",
    ),
    pytest.param(
        short_book("book-short-four", [[["가."]], [["나."]], [["다.", "라."]], [["마."]]]),
        id="four-chapters-of-one",
    ),
]


@pytest.mark.parametrize("short", SHORT_BOOKS)
def test_문단이_넷뿐인_짧은_책도_장면의_세_종류와_빈_구간을_갖춘_묶음이_된다(
    tmp_path: Path, no_setting_env: None, short: dict[str, Any]
) -> None:
    """1차 리뷰 BEH-4, 2차 리뷰 BEH-2: 문단이 넷이면 챕터가 몇 개이든 S3.6의 조건(장면에 속하지
    않는 구간이 책마다 하나 이상, 장면의 세 종류)을 채울 수 있다. 장면 하나에 문단을 여럿 담거나
    챕터마다 첫 문단을 비워 두느라 그런 책을 거부하면, 견본 한 권이 짧을 때 세 권 모두 만들어지지
    않는다. 다른 책의 묶음은 짧은 책이 함께 있어도 바이트까지 그대로다.
    """
    books = [*sample_books(), short]
    output_dir = tmp_path / "out"
    alone_dir = tmp_path / "alone"
    assert run(write_input(tmp_path, sample_books()), alone_dir) == 0

    assert run(write_input(tmp_path, books), output_dir) == 0

    assert files_in(output_dir) == sorted(f"{book['id']}.zip" for book in books)
    for book_id in BOOK_IDS:
        assert (output_dir / f"{book_id}.zip").read_bytes() == (
            alone_dir / f"{book_id}.zip"
        ).read_bytes()
    path = output_dir / f"{short['id']}.zip"
    bundle = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES).read(path.read_bytes())
    assert bundle.errors == []
    result = validate_book_bundle(
        bundle,
        registered_models=[EmbeddingModelInfo(name="test-random", dim=512)],
        accepted_schema_version_no=1,
    )
    assert (result.errors, result.ignored_fields, result.normalized_embeddings) == ((), (), ())
    layout = layout_of(short)
    scenes = unzip(path).scenes
    covered: set[int] = set()
    for scene in scenes:
        assert scene["start_sentence_idx"] in layout.paragraph_firsts
        assert scene["end_sentence_idx"] in layout.paragraph_lasts
        assert chapter_of(layout, scene["start_sentence_idx"]) == chapter_of(
            layout, scene["end_sentence_idx"]
        )
        covered.update(range(scene["start_sentence_idx"], scene["end_sentence_idx"] + 1))
    assert set(range(len(layout.texts))) - covered, "장면에 속하지 않는 문장이 없다"
    assert any(scene["mentioned_tracks"] for scene in scenes)
    assert any(has_labels(scene) for scene in scenes)
    assert any(not scene["mentioned_tracks"] and not has_labels(scene) for scene in scenes)


# --- TC-3.6.4 와 틀린 입력 ----------------------------------------------------------------


@pytest.mark.parametrize("output_exists", [True, False], ids=["output-exists", "no-output"])
def test_입력_파일이_없으면_README의_절을_알리고_아무_파일도_만들지_않는다(
    tmp_path: Path, no_setting_env: None, capsys: pytest.CaptureFixture[str], output_exists: bool
) -> None:
    """TC-3.6.4."""
    output_dir = tmp_path / "out"
    if output_exists:
        output_dir.mkdir()

    code = run(tmp_path / "missing.json", output_dir)

    captured = capsys.readouterr()
    assert code != 0
    assert README_SECTION in captured.out + captured.err
    assert output_dir.exists() is output_exists
    assert files_in(output_dir) == []


def malformed(mutate_name: str) -> object:
    """sample_books()의 두 번째 책(book-beta)만 틀리게 바꾼 입력."""
    books = sample_books()
    beta = books[1]
    match mutate_name:
        case "not-a-list":
            return {"books": books}
        case "no-books":
            return []
        case "bad-id":
            beta["id"] = "Book_Beta"
        case "duplicate-id":
            beta["id"] = "book-alpha"
        case "no-title":
            del beta["title"]
        case "author-not-string":
            beta["author"] = 7
        case "no-chapters":
            beta["chapters"] = []
        case "empty-paragraph":
            beta["chapters"][0]["paragraphs"][2] = []
        case "sentence-not-string":
            beta["chapters"][0]["paragraphs"][0][1] = 3
        case "too-short":
            # 문단이 모두 셋이면 장면이 없는 문단 하나를 남기고 장면을 세 종류로 나눌 수 없다.
            # 넷이면 챕터가 몇 개이든 만든다(SHORT_BOOKS).
            beta["chapters"] = [
                {"title": "제1장", "paragraphs": [["가."], ["나."]]},
                {"title": "제2장", "paragraphs": [["다.", "라."]]},
            ]
        case _:
            raise AssertionError(mutate_name)
    return books


@pytest.mark.parametrize(
    ("mutate_name", "expected"),
    [
        ("not-a-list", "목록"),
        ("no-books", "책"),
        ("bad-id", "books[1].id"),
        ("duplicate-id", "books[1].id"),
        ("no-title", "books[1].title"),
        ("author-not-string", "books[1].author"),
        ("no-chapters", "books[1].chapters"),
        ("empty-paragraph", "books[1].chapters[0].paragraphs[2]"),
        ("sentence-not-string", "books[1].chapters[0].paragraphs[0][1]"),
        ("too-short", "book-beta"),
    ],
)
def test_입력의_모양이_틀리면_틀린_곳을_알리고_어느_책의_zip도_만들지_않는다(
    tmp_path: Path,
    no_setting_env: None,
    capsys: pytest.CaptureFixture[str],
    mutate_name: str,
    expected: str,
) -> None:
    output_dir = tmp_path / "out"

    code = run(write_input(tmp_path, malformed(mutate_name)), output_dir)

    captured = capsys.readouterr()
    assert code != 0
    assert expected in captured.err
    # 틀린 것은 book-beta뿐이지만 book-alpha의 zip도 만들지 않는다.
    assert files_in(output_dir) == []


def put_in_beta(books: list[dict[str, Any]], path: tuple[str | int, ...], value: str) -> None:
    """book-beta 안의 path 자리에 value를 넣는다."""
    node: Any = books[1]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value


# 백엔드가 저장하지 못해 거부하는 글자(3차 리뷰 COR-4). U+0000은 데이터베이스의 text에 담기지 않고,
# 짝이 없는 서로게이트는 UTF-8로 나타낼 수 없다. 입력에는 JSON의 \u 이스케이프로 들어온다.
# (book-beta 안의 자리, 넣는 값, 알려야 하는 위치, 알려야 하는 글자)
UNSTORABLE_INPUTS = [
    pytest.param(("title",), "견본\u0000", "books[1].title", "U+0000", id="title-nul"),
    pytest.param(("author",), "작가\ud800", "books[1].author", "U+D800", id="author-surrogate"),
    pytest.param(("language",), "k\u0000o", "books[1].language", "U+0000", id="language-nul"),
    pytest.param(
        ("chapters", 0, "title"),
        "제1\udfff장",
        "books[1].chapters[0].title",
        "U+DFFF",
        id="chapter-title-surrogate",
    ),
    pytest.param(
        ("chapters", 0, "paragraphs", 0, 1),
        "문장\u0000이다.",
        "books[1].chapters[0].paragraphs[0][1]",
        "U+0000",
        id="sentence-nul",
    ),
    pytest.param(
        ("chapters", 1, "paragraphs", 2, 0),
        "\udc00문장이다.",
        "books[1].chapters[1].paragraphs[2][0]",
        "U+DC00",
        id="sentence-surrogate",
    ),
]


@pytest.mark.parametrize(("path", "value", "where", "character"), UNSTORABLE_INPUTS)
def test_입력에_저장할_수_없는_글자가_있으면_틀린_곳을_알리고_어느_책의_zip도_만들지_않는다(
    tmp_path: Path,
    no_setting_env: None,
    capsys: pytest.CaptureFixture[str],
    path: tuple[str | int, ...],
    value: str,
    where: str,
    character: str,
) -> None:
    """만든 묶음은 백엔드의 검증을 오류 없이 통과해야 한다(E3 S3.6). 백엔드가 거부할 글자가 든
    입력으로 묶음을 만들거나, traceback으로 끝나면 안 된다. 입력이 틀렸을 때의 종료 코드 2로 끝난다.
    """
    books = sample_books()
    put_in_beta(books, path, value)
    input_path = tmp_path / "books.json"
    # 짝이 없는 서로게이트는 UTF-8로 쓸 수 없으므로 \u 이스케이프로 쓴다.
    input_path.write_text(json.dumps(books, ensure_ascii=True), encoding="utf-8")
    output_dir = tmp_path / "out"

    code = run(input_path, output_dir)

    captured = capsys.readouterr()
    assert code == 2
    assert where in captured.err
    assert character in captured.err
    assert files_in(output_dir) == []


def test_입력이_JSON이_아니면_알리고_아무_파일도_만들지_않는다(
    tmp_path: Path, no_setting_env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = tmp_path / "books.json"
    input_path.write_text("[{", encoding="utf-8")
    output_dir = tmp_path / "out"

    code = run(input_path, output_dir)

    assert code != 0
    assert "JSON" in capsys.readouterr().err
    assert files_in(output_dir) == []


# --- TC-6.1.10 ----------------------------------------------------------------------------

# 예시 묶음의 언급된 곡의 제목과, 사람이 Spotify에서 곡을 확인하고 고른 트랙 ID(D-68). 값은 step
# 파일에 적혀 온 것을 글자 그대로 옮겼으며, 스크립트의 상수에서 가져오지 않는다.
GYMNOPEDIE = "Gymnopédies: No. 1"
CLAIR_DE_LUNE = "Clair de lune"
ARIRANG = "Arirang"
CHOSEN_SPOTIFY_TRACK_IDS = {
    GYMNOPEDIE: "0hZBK2IS2uKdWVwEWXX1vB",
    CLAIR_DE_LUNE: "6Er8Fz6fuZNi5cvwQjv1ya",
}
SPOTIFY_TRACK_ID_FIELD = "spotify_track_id"
# Spotify 트랙 ID의 형식(docs/AI_CONTRACT.md 4.3절, ADR-068). 문자열 전체가 맞아야 한다.
SPOTIFY_TRACK_ID_FORMAT = re.compile(r"[0-9A-Za-z]{22}")


def test_예시_묶음의_두_곡에만_사람이_고른_Spotify_트랙_ID가_있고_검증을_지나_쌍이_된다(
    made: Path,
) -> None:
    """TC-6.1.10.

    두 곡의 값은 제목마다 받은 값과 글자 그대로 견준다. 형식만 맞는 다른 값, 두 곡의 값을 서로
    바꾼 것, 두 곡에 같은 값을 넣은 것을 걸러 내기 위해서다. `Arirang`에는 ID가 없다. 만든 묶음은
    백엔드의 검증을 오류 없이, 이 필드를 무시한 필드로 알리지 않고 지나며, 검증을 마친 곡의 쌍이
    받은 값이다. 두 번 만든 zip이 바이트까지 같다는 것은 TC-3.6.2의 테스트가 본다.
    """
    reader = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES)
    for book_id in BOOK_IDS:
        path = made / f"{book_id}.zip"
        tracks = [track for scene in unzip(path).scenes for track in scene["mentioned_tracks"]]
        titles = [track["title"] for track in tracks]

        # 전제: 세 곡이 하나 이상씩 있고, 다른 곡은 없다. 없으면 아래의 단언이 아무것도 보지 않는다.
        for title in (GYMNOPEDIE, CLAIR_DE_LUNE, ARIRANG):
            assert title in titles, (book_id, title)
        assert set(titles) == {GYMNOPEDIE, CLAIR_DE_LUNE, ARIRANG}, book_id

        # 묶음의 항목. 두 곡은 키가 title, artist, spotify_track_id의 순서이고 값이 받은 그대로다.
        written: dict[str, set[str]] = {GYMNOPEDIE: set(), CLAIR_DE_LUNE: set()}
        for track in tracks:
            if track["title"] == ARIRANG:
                assert track.get(SPOTIFY_TRACK_ID_FIELD) is None, (book_id, track)
                continue
            assert list(track) == ["title", "artist", SPOTIFY_TRACK_ID_FIELD], (book_id, track)
            assert track[SPOTIFY_TRACK_ID_FIELD] == CHOSEN_SPOTIFY_TRACK_IDS[track["title"]], (
                book_id,
                track,
            )
            written[track["title"]].add(track[SPOTIFY_TRACK_ID_FIELD])

        # 묶음에 적힌 두 값은 서로 다르고, testcase.md의 예시 값이 아니며, 형식에 맞는다.
        [gymnopedie_id] = written[GYMNOPEDIE]
        [clair_de_lune_id] = written[CLAIR_DE_LUNE]
        assert gymnopedie_id != clair_de_lune_id
        assert {gymnopedie_id, clair_de_lune_id}.isdisjoint({ID1, ID2})
        assert SPOTIFY_TRACK_ID_FORMAT.fullmatch(gymnopedie_id)
        assert SPOTIFY_TRACK_ID_FORMAT.fullmatch(clair_de_lune_id)

        # 백엔드의 검증. 오류와 무시한 필드가 없고, 검증을 마친 곡의 쌍이 받은 값이다.
        bundle = reader.read(path.read_bytes())
        assert bundle.errors == []
        result = validate_book_bundle(
            bundle,
            registered_models=[EmbeddingModelInfo(name="test-random", dim=512)],
            accepted_schema_version_no=1,
        )
        assert result.errors == ()
        assert result.ignored_fields == ()
        assert result.book is not None
        validated = [track for scene in result.book.scenes for track in scene.mentioned_tracks]
        assert [track.title for track in validated] == titles
        for track in validated:
            expected = (
                ()
                if track.title == ARIRANG
                else (StreamingTrackRef("spotify", CHOSEN_SPOTIFY_TRACK_IDS[track.title]),)
            )
            assert track.refs == expected, (book_id, track)


# --- TC-3.6.5 -----------------------------------------------------------------------------


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.mark.integration
def test_만든_묶음은_관리자가_올리면_적재되고_다시_올리면_버전_2다(
    tmp_path: Path, clean_db: str, client: TestClient
) -> None:
    """TC-3.6.5."""
    output_dir = tmp_path / "out"
    assert run(write_input(tmp_path, sample_books()), output_dir) == 0
    data = (output_dir / "book-alpha.zip").read_bytes()
    token = add_admin_login(clean_db)

    first = upload(client, token, data, filename="book-alpha.zip")
    second = upload(client, token, data, filename="book-alpha.zip")

    assert first.status_code == 200, first.text
    assert first.json() == {
        "bundle_type": "book",
        "book": {"id": "book-alpha", "version_no": 1},
        "ignored_fields": [],
        "normalized_embeddings": [],
    }
    assert second.status_code == 200, second.text
    assert second.json() == {
        "bundle_type": "book",
        "book": {"id": "book-alpha", "version_no": 2},
        "ignored_fields": [],
        "normalized_embeddings": [],
    }
