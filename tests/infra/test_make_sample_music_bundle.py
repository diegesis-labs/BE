"""`scripts/make_sample_music_bundle.py`의 테스트 (E5 S5.7, TC-5.7.1부터 TC-5.7.4).

- TC-5.7.1: 만든 zip을 백엔드의 어댑터(ZipBundleReader)로 읽고 `test-random`(512)만 등록된 모델로
  넘겨 검증(validate_music_bundle)하면 읽기의 오류, 검증의 오류, 무시한 필드, 정규화한 벡터가 모두
  없다. 처음 올릴 때와, 같은 곡이 이미 적재된 뒤에 다시 올릴 때를 함께 본다. 스크립트가 도는 동안
  소켓을 여는 함수를 부르면 실패한다. 벡터는 32비트 실수로 담겨 있다.
- TC-5.7.2: 서로 다른 폴더에 두 번 돌리면 zip이 바이트까지 같다. 두 번의 실행은 서로 다른
  프로세스에서, 서로 다른 해시 시드(PYTHONHASHSEED)와 서로 다른 가짜 시각으로 돈다. 가짜 시각은
  tests/infra/test_make_sample_bundles.py의 것을 쓰며, 그것이 시각을 읽는 흔한 방법에 모두 닿는지는
  그 파일이 확인한다. step이 적은 실행 방법(`python scripts/make_sample_music_bundle.py`)대로 파일을
  바로 실행해도 같은 바이트가 나온다.
- TC-5.7.3: 만든 묶음의 내용을 어댑터를 거치지 않고 직접 열어 본다.
- TC-5.7.4(integration): 가짜 음원 저장소에 예시 곡의 음원을 두고 관리자의 쿠키로 두 번 올리면 버전
  1과 2로 적재되고, 음원을 뺀 뒤에 올리면 422이며 아무것도 바뀌지 않는다.

기대값은 스크립트의 상수를 가져오지 않고 testcase.md, D-65, step의 표에 적힌 값을 그대로 적는다.
스크립트의 상수가 틀렸을 때 테스트가 같이 틀리지 않게 하기 위해서다. 실제 R2와 네트워크에는 기대지
않는다(ADR-064).
"""

import ast
import json
import math
import os
import socket
import subprocess
import sys
import zipfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.adapters.bundle import ZipBundleReader
from app.admin.music_validation import validate_music_bundle
from app.core.ports import EmbeddingModelInfo, LoadedTrack
from app.core.storage import set_object_storage_factory
from app.main import create_app
from scripts.make_sample_music_bundle import main, parse_args
from tests.admin.test_router_integration import add_admin_login, assert_bundle_invalid, upload
from tests.admin.test_router_music_integration import (
    current_versions,
    music_row_counts,
    music_success,
    storage_factory,
    stored_keys,
)
from tests.infra.test_make_sample_bundles import (
    CLOCK_PATCH,
    EPOCH_2001,
    EPOCH_2031,
    GEMS_VALUES,
    MAX_UNCOMPRESSED_BYTES,
    NORM_TOLERANCE,
    files_in,
    has_labels,
    jsonl,
    run_in_subprocess,
)
from tests.support.music import FakeObjectStorage
from tests.support.settings import SETTING_ENV_NAMES

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "make_sample_music_bundle.py"

ZIP_NAME = "sample-music.zip"
VECTOR_FILE = "segment_embeddings.test-random.parquet"
ZIP_NAMES = ["manifest.json", "tracks.jsonl", "segments.jsonl", VECTOR_FILE]
TEST_RANDOM = {"name": "test-random", "dim": 512}

# 예시 곡의 값(D-65와 step의 표).
TRACK_ID = "sample_moonlight_sonata"
DURATION_MS = 335539
AUDIO_KEY = "audio/sample_moonlight_sonata.mp3"
EXPECTED_TRACK = {
    "id": TRACK_ID,
    "title": 'Piano Sonata No. 14 "Moonlight", Op. 27 No. 2: I. Adagio sostenuto',
    "artist": "Ludwig van Beethoven",
    "duration_ms": DURATION_MS,
    "audio_file": "sample_moonlight_sonata.mp3",
    "license": "Public Domain",
    "attribution": (
        'Piano Sonata No. 14 "Moonlight", I. Adagio sostenuto by Ludwig van Beethoven, '
        "performed by Paul Pitman (Musopen, Public Domain)"
    ),
}
# 구간 줄에 올 수 있는 필드(docs/AI_CONTRACT.md 3.3절).
SEGMENT_FIELDS = {"id", "track_id", "start_ms", "end_ms", "valence", "arousal", "tags", "gems"}

# 스크립트가 import해도 되는 모듈. 네트워크, 데이터베이스, 설정, app/의 코드에 닿는 것은 없다.
# scripts 아래에서는 예시 책 묶음 스크립트의 도우미만 가져다 쓴다(같은 방식으로 만든다).
SAFE_MODULES = {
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
SHARED_SCRIPT = "scripts.make_sample_bundles"


def run(out: Path) -> int:
    return main(["--out", str(out)])


@pytest.fixture
def no_setting_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """설정 클래스가 읽는 환경변수를 모두 지운다. 스크립트는 DATABASE_URL과 R2의 값 없이 돈다."""
    for name in SETTING_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def made(tmp_path: Path, no_setting_env: None) -> Path:
    """아직 없는 폴더에 만든 예시 음악 묶음의 경로."""
    path = tmp_path / "out" / ZIP_NAME
    assert run(path) == 0
    return path


# --- 묶음을 직접 읽기 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Unzipped:
    names: list[str]
    contents: dict[str, bytes]
    manifest: dict[str, Any]
    tracks: list[dict[str, Any]]
    segments: list[dict[str, Any]]
    vector_ids: list[str]
    vectors: list[list[float]]
    embedding_type: pa.DataType


def unzip(path: Path) -> Unzipped:
    """어댑터를 거치지 않고 zip을 직접 연다. 어댑터가 틀려도 이 테스트가 같이 틀리지 않게 한다."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        contents = {name: archive.read(name) for name in names}
    table = pq.read_table(pa.BufferReader(contents[VECTOR_FILE]))
    return Unzipped(
        names=names,
        contents=contents,
        manifest=json.loads(contents["manifest.json"].decode("utf-8")),
        tracks=jsonl(contents["tracks.jsonl"]),
        segments=jsonl(contents["segments.jsonl"]),
        vector_ids=table.column("id").to_pylist(),
        vectors=table.column("embedding").to_pylist(),
        embedding_type=table.schema.field("embedding").type,
    )


def covered_ms(segments: Sequence[dict[str, Any]]) -> int:
    """구간들이 덮는 길이의 합. 겹친 곳은 한 번만 센다."""
    total = 0
    reach = 0
    for start, end in sorted((segment["start_ms"], segment["end_ms"]) for segment in segments):
        if end > reach:
            total += end - max(start, reach)
            reach = end
    return total


# --- TC-5.7.1 -----------------------------------------------------------------------------


def refusing(name: str, called: list[str]) -> Callable[..., object]:
    def refuse(*args: object, **kwargs: object) -> object:
        called.append(name)
        raise AssertionError(f"스크립트가 socket.{name}을(를) 불렀다")

    return refuse


@pytest.mark.parametrize(
    "loaded",
    [(), (LoadedTrack(id=TRACK_ID, storage_key=AUDIO_KEY),)],
    ids=["first-load", "reload"],
)
def test_만든_묶음은_음악_묶음의_검증을_그대로_통과하고_네트워크를_쓰지_않는다(
    tmp_path: Path,
    no_setting_env: None,
    monkeypatch: pytest.MonkeyPatch,
    loaded: tuple[LoadedTrack, ...],
) -> None:
    """TC-5.7.1."""
    output_dir = tmp_path / "out"
    called: list[str] = []

    with monkeypatch.context() as patch:
        for name in ("socket", "create_connection", "getaddrinfo"):
            patch.setattr(socket, name, refusing(name, called))
        code = run(output_dir / ZIP_NAME)

    assert code == 0
    assert called == []
    assert files_in(output_dir) == [ZIP_NAME]
    path = output_dir / ZIP_NAME
    bundle = ZipBundleReader(max_uncompressed_bytes=MAX_UNCOMPRESSED_BYTES).read(path.read_bytes())
    assert bundle.manifest_read
    assert bundle.errors == []
    result = validate_music_bundle(
        bundle,
        registered_models=[EmbeddingModelInfo(name="test-random", dim=512)],
        accepted_schema_version_no=1,
        loaded_tracks=loaded,
    )
    assert result.stopped is False
    assert result.errors == ()
    assert result.ignored_fields == ()
    assert result.normalized_embeddings == ()
    assert result.tracks is not None
    [track] = result.tracks
    assert (track.id, track.storage_key) == (TRACK_ID, AUDIO_KEY)
    assert len(track.segments) == len(unzip(path).segments)
    # 32비트 실수로 담는다. 64비트로 담으면 검증은 통과하지만 규격의 권고(백엔드가 저장하는
    # 타입)와 다르다.
    assert unzip(path).embedding_type == pa.list_(pa.float32())


def test_스크립트는_app과_네트워크와_데이터베이스를_import하지_않고_파일을_읽지_않는다() -> None:
    """스크립트는 규격만 보고 묶음을 만든다. 음원 파일을 읽지 않고, 네트워크와 데이터베이스와 서버에
    닿지 않는다. 검증 로직을 가져다 쓰면 검증이 틀렸을 때 스크립트도 같이 틀린다.
    """
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "상대 import를 쓰지 않는다"
            assert node.module is not None
            imported.add(node.module)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                called.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                called.add(node.func.attr)
    for module in imported:
        if module.split(".")[0] == "scripts":
            assert module == SHARED_SCRIPT, module
        else:
            assert module.split(".")[0] in SAFE_MODULES, module
    assert SHARED_SCRIPT in imported, "예시 책 묶음 스크립트의 도우미를 다시 적지 않는다"
    assert not called & {"open", "read_bytes", "read_text"}


def test_출력의_기본_경로는_레포_최상위의_samples_sample_music_zip이다() -> None:
    assert parse_args([]).out == REPO_ROOT / "samples" / ZIP_NAME


# --- TC-5.7.2 -----------------------------------------------------------------------------

RUN_SCRIPT = (
    CLOCK_PATCH
    + """
from scripts.make_sample_music_bundle import main

sys.exit(main(sys.argv[1:]))
"""
)


def test_서로_다른_폴더에_두_번_만들어도_바이트까지_같은_zip이_나온다(tmp_path: Path) -> None:
    """TC-5.7.2."""
    first, second = tmp_path / "first" / ZIP_NAME, tmp_path / "second" / ZIP_NAME
    for path, epoch, hash_seed in ((first, EPOCH_2001, "1"), (second, EPOCH_2031, "2")):
        completed = run_in_subprocess(
            RUN_SCRIPT, ["--out", str(path)], epoch=epoch, hash_seed=hash_seed
        )
        assert completed.returncode == 0, completed.stderr

    assert files_in(first.parent) == [ZIP_NAME]
    assert files_in(second.parent) == [ZIP_NAME]
    assert first.read_bytes() == second.read_bytes()


def test_스크립트_파일을_다른_폴더에서_바로_실행해도_같은_zip이_나온다(
    tmp_path: Path, no_setting_env: None
) -> None:
    """step의 실행 방법은 `uv run python scripts/make_sample_music_bundle.py --out ...`이다.

    파일을 바로 실행하면 sys.path의 맨 앞이 scripts/ 폴더가 되고, 작업 폴더가 레포 최상위가 아니어도
    돌아야 한다. 이때 나온 zip이 테스트 안에서 만든 것과 바이트까지 같다.
    """
    in_process = tmp_path / "in-process" / ZIP_NAME
    assert run(in_process) == 0
    direct = tmp_path / "direct" / ZIP_NAME
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    env = {name: value for name, value in os.environ.items() if name not in SETTING_ENV_NAMES}
    env.pop("PYTHONPATH", None)
    env["PYTHONHASHSEED"] = "3"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(direct)],
        cwd=elsewhere,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert direct.read_bytes() == in_process.read_bytes()
    assert files_in(elsewhere) == []


# --- TC-5.7.3 -----------------------------------------------------------------------------


def test_만든_묶음의_내용은_D_65의_곡과_자리_채움의_규칙을_따른다(made: Path) -> None:
    """TC-5.7.3."""
    bundle = unzip(made)

    # 파일과 manifest.json. 모델은 test-random(512) 하나뿐이고 muq-mulan의 이름은 어디에도 없다.
    assert bundle.names == ZIP_NAMES
    assert bundle.manifest == {
        "bundle_type": "music",
        "schema_version_no": 1,
        "created_at": bundle.manifest["created_at"],
        "embedding_models": [TEST_RANDOM],
        "files": {
            "tracks": "tracks.jsonl",
            "segments": "segments.jsonl",
            "embeddings": {"test-random": VECTOR_FILE},
        },
    }
    assert isinstance(bundle.manifest["created_at"], str)
    for name, content in bundle.contents.items():
        assert b"muq-mulan" not in content, name

    # 곡은 하나이며 값이 D-65와 같다.
    assert bundle.tracks == [EXPECTED_TRACK]
    assert "Paul Pitman" in bundle.tracks[0]["attribution"]
    assert "Musopen" in bundle.tracks[0]["attribution"]

    # 구간. 여덟 개 이상이고, 모두 그 곡의 길이 안에 있으며, ID가 겹치지 않는다.
    segments = bundle.segments
    assert len(segments) >= 8
    assert len({segment["id"] for segment in segments}) == len(segments)
    for segment in segments:
        assert set(segment) <= SEGMENT_FIELDS, segment["id"]
        assert segment["track_id"] == TRACK_ID
        assert isinstance(segment["id"], str)
        start, end = segment["start_ms"], segment["end_ms"]
        assert type(start) is int and type(end) is int, segment["id"]
        assert 0 <= start < end <= DURATION_MS, segment["id"]
    # 길이가 모두 같지는 않고, 어느 구간에도 들지 않는 부분이 있다.
    assert len({segment["end_ms"] - segment["start_ms"] for segment in segments}) > 1
    assert covered_ms(segments) < DURATION_MS

    # 평가 라벨은 일부 구간에만 있고, 값은 규격의 범위 안이다.
    assert any(has_labels(segment) for segment in segments)
    assert any(not has_labels(segment) for segment in segments)
    for segment in segments:
        for key in ("valence", "arousal"):
            if segment.get(key) is not None:
                assert -1 <= segment[key] <= 1, segment["id"]
        if segment.get("tags") is not None:
            assert segment["tags"]
            assert all(isinstance(tag, str) and tag for tag in segment["tags"])
        if segment.get("gems") is not None:
            assert segment["gems"]
            assert set(segment["gems"]) <= GEMS_VALUES
            assert len(set(segment["gems"])) == len(segment["gems"])

    # 벡터. 구간마다 하나씩, 512개이고 길이가 1이며, 구간마다 다르다.
    assert bundle.vector_ids == [segment["id"] for segment in segments]
    for vector in bundle.vectors:
        assert len(vector) == 512
        assert abs(math.hypot(*vector) - 1) <= NORM_TOLERANCE
    assert len({tuple(vector) for vector in bundle.vectors}) == len(bundle.vectors)


def test_구간의_범위를_재는_도구는_빈틈과_겹침을_구별한다() -> None:
    """TC-5.7.3의 '덮이지 않은 부분'은 covered_ms로 판정하므로, 그 도구가 맞는지 확인한다."""

    def spans(*pairs: tuple[int, int]) -> list[dict[str, Any]]:
        return [{"start_ms": start, "end_ms": end} for start, end in pairs]

    assert covered_ms(spans((0, 10), (10, 30))) == 30
    assert covered_ms(spans((10, 30), (0, 10))) == 30
    assert covered_ms(spans((0, 20), (5, 15), (10, 30))) == 30
    assert covered_ms(spans((2, 10), (15, 20))) == 13
    assert covered_ms([]) == 0


# --- TC-5.7.4 -----------------------------------------------------------------------------


@pytest.fixture
def storage() -> FakeObjectStorage:
    """예시 곡의 음원을 가진 가짜 음원 저장소."""
    return FakeObjectStorage({AUDIO_KEY})


@pytest.fixture
def client(clean_db: str, storage: FakeObjectStorage) -> Iterator[TestClient]:
    app = create_app()
    set_object_storage_factory(app, storage_factory(storage))
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.integration
def test_만든_묶음은_음원이_있으면_버전_1과_2로_적재되고_음원을_빼면_422다(
    tmp_path: Path, clean_db: str, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.7.4."""
    path = tmp_path / ZIP_NAME
    assert run(path) == 0
    data = path.read_bytes()
    segment_count = len(unzip(path).segments)
    token = add_admin_login(clean_db)

    first = upload(client, token, data, filename=ZIP_NAME)
    second = upload(client, token, data, filename=ZIP_NAME)

    assert first.status_code == 200, first.text
    assert first.json() == music_success(
        [(TRACK_ID, 1)], new_track_count=1, segment_count=segment_count
    )
    assert second.status_code == 200, second.text
    assert second.json() == music_success(
        [(TRACK_ID, 2)], new_track_count=0, segment_count=segment_count
    )
    assert current_versions(clean_db) == [(TRACK_ID, 2)]
    assert stored_keys(clean_db) == {TRACK_ID: AUDIO_KEY}
    loaded_rows = music_row_counts(clean_db)

    storage.keys.discard(AUDIO_KEY)
    third = upload(client, token, data, filename=ZIP_NAME)

    [item] = assert_bundle_invalid(third)
    assert (item["file"], item["line_no"]) == ("tracks.jsonl", 1)
    assert "sample_moonlight_sonata.mp3" in item["reason"]
    assert music_row_counts(clean_db) == loaded_rows
    assert current_versions(clean_db) == [(TRACK_ID, 2)]
