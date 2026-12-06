"""예시 음악 묶음(zip)을 만드는 스크립트(docs/DECISIONS.md의 D-65, E5의 S5.7).

음악팀의 실제 음악 묶음이 오기 전에 프론트엔드와 위치 알림 Epic(E6)이 쓸 음악을 만든다. 곡은
백엔드 담당자가 음원 저장소(R2)에 올려 둔 한 곡이다. 이 스크립트는 그 곡의 정보를 상수로 가지고,
구간을 정해진 표대로 나누고, `test-random` 모델의 무작위 벡터를 붙여 음악 묶음
(docs/AI_CONTRACT.md 3절, 규격 버전 1) zip 하나를 만든다. 이 묶음의 구간, 평가 라벨, 벡터에는
뜻이 없다(D-65).

## 실행 방법

    uv run python scripts/make_sample_music_bundle.py              # samples/sample-music.zip
    uv run python scripts/make_sample_music_bundle.py --out PATH

`uv run python -m scripts.make_sample_music_bundle`로 실행해도 된다. 출력의 기본 경로는 레포
최상위의 `samples/sample-music.zip`이며, 폴더가 없으면 만들고 같은 이름의 파일이 있으면
덮어쓴다. `samples/`는 git이 무시한다. 음원을 저장소에 올리는 일과 만든 묶음을 관리자 API로
올리는 일은 사람이 한다.

## 만드는 묶음

- 곡은 SAMPLE_TRACK 하나다. 음원의 키는 `audio/<audio_file>`이며, 묶음을 올리기 전에 그 키에
  음원이 있어야 적재된다(AI_CONTRACT.md 3.5절).
- 구간은 SEGMENTS의 표대로 나눈다. 여덟 개 이상이고 길이가 서로 다르며, 곡의 맨 앞과 맨 뒤와
  가운데 한 토막은 어느 구간에도 넣지 않는다. 평가 라벨은 일부 구간에만 담는다. 관리자 화면과
  이후 Epic이 여러 모양의 구간을 이 곡으로 확인하기 위해서다. 구간이 음악의 구조와 맞을 필요는
  없다.
- 벡터는 `test-random` 모델의 512차원이며 구간마다 다르다. 실제 모델의 이름(`muq-mulan`)을 쓰지
  않는다. 가짜 벡터가 실제 벡터와 비교되면 안 되기 때문이다(D-58, D-65). 예시 책 묶음의 장면
  벡터와 같은 모델이므로 위치 알림에서 둘을 비교할 수 있다. 값은 길이가 1이 되도록 정규화한 뒤
  32비트 실수로 담으며, 32비트로 바꾼 뒤에도 길이가 1에서 0.001 안에 있으므로 백엔드는
  "정규화했다"고 알리지 않는다(ADR-045).
- 규격에 없는 필드를 넣지 않는다. 그래서 백엔드의 검증을 오류 없이, 무시한 필드 없이, 정규화한
  벡터 없이 통과한다.

## 언제나 같은 바이트

예시 책 묶음 스크립트(scripts/make_sample_bundles.py)와 같은 방법을 쓰며, 그 스크립트의 함수와
고정된 시각을 가져다 쓴다. 무작위 벡터의 시드는 곡의 ID다(SHAKE-256. 실행마다 달라지는
`hash()`와 `random` 모듈을 쓰지 않는다). `manifest.json`의 `created_at`과 zip 안의 파일 시각은
고정된 값이고, zip 안의 파일의 순서, 압축 방식과 수준, 파일의 속성도 고정한다.

## 지키는 것

- 음원 파일을 읽지 않는다. 네트워크를 쓰지 않고, 음원 저장소와 데이터베이스와 서버에 접속하지
  않으며, 설정 클래스(`app/core/config.py`)를 읽지 않는다. R2의 값과 `DATABASE_URL`이 없어도
  돈다.
- `app/`의 코드를 import하지 않는다. 스크립트가 검증 로직을 가져다 쓰면 검증이 틀렸을 때
  스크립트도 같이 틀린다. 검증은 테스트가 백엔드의 검증에 넣어 본다
  (tests/infra/test_make_sample_music_bundle.py).

## 종료 코드

- 0: 묶음을 만들었다.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# `python scripts/make_sample_music_bundle.py`로 실행하면 sys.path의 맨 앞이 scripts/ 폴더가 되어,
# 레포 최상위의 scripts 패키지(예시 책 묶음 스크립트)를 찾지 못한다. 그때에만 레포 최상위를 더한다.
# `python -m`으로 실행하거나 테스트에서 import하면 __package__가 "scripts"이므로 더하지 않는다.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.make_sample_bundles import (
    CREATED_AT,
    MANIFEST_FILE,
    MODEL_DIM,
    MODEL_NAME,
    REPO_ROOT,
    Labels,
    jsonl_bytes,
    manifest_bytes,
    parquet_bytes,
    placeholder_vectors,
    zip_bytes,
)

DEFAULT_OUT = REPO_ROOT / "samples" / "sample-music.zip"

# 음악 묶음의 규격(docs/AI_CONTRACT.md 3절). 이 스크립트는 규격 1의 묶음을 만드는 코드다. 책 묶음의
# 번호와 따로 센다.
SCHEMA_VERSION_NO = 1
TRACKS_FILE = "tracks.jsonl"
SEGMENTS_FILE = "segments.jsonl"
# 벡터의 모델은 예시 책 묶음과 같은 test-random(512)이다(ADR-043, D-58, D-65).
EMBEDDINGS_FILE = f"segment_embeddings.{MODEL_NAME}.parquet"
# 음원 저장소 안의 음원의 키는 이 접두어 뒤에 audio_file을 붙인 값이다(ADR-062).
AUDIO_PREFIX = "audio/"


@dataclass(frozen=True)
class SampleTrack:
    """tracks.jsonl의 곡 한 줄. 필드의 순서는 docs/AI_CONTRACT.md 3.2절의 표와 같다."""

    id: str
    title: str
    artist: str
    duration_ms: int
    audio_file: str
    license: str
    attribution: str


# 예시 곡(D-65). 베토벤의 피아노 소나타 14번 "월광" 1악장을 Paul Pitman이 연주한 Musopen의 퍼블릭
# 도메인 녹음이다. duration_ms는 백엔드 담당자가 저장소에 올린 음원 파일의 길이다.
SAMPLE_TRACK = SampleTrack(
    id="sample_moonlight_sonata",
    title='Piano Sonata No. 14 "Moonlight", Op. 27 No. 2: I. Adagio sostenuto',
    artist="Ludwig van Beethoven",
    duration_ms=335_539,
    audio_file="sample_moonlight_sonata.mp3",
    license="Public Domain",
    attribution=(
        'Piano Sonata No. 14 "Moonlight", I. Adagio sostenuto by Ludwig van Beethoven, '
        "performed by Paul Pitman (Musopen, Public Domain)"
    ),
)

# 평가 라벨의 자리 채움. docs/AI_CONTRACT.md 2절의 "라벨에 대한 규칙"을 지킨다.
LABELS_MELANCHOLIC = Labels(
    valence=-0.55, arousal=-0.6, tags=("melancholic", "calm"), gems=("sadness", "nostalgia")
)
LABELS_DREAMY = Labels(
    valence=-0.3, arousal=-0.45, tags=("dreamy", "quiet"), gems=("peacefulness", "transcendence")
)
LABELS_BROODING = Labels(
    valence=-0.6, arousal=-0.15, tags=("somber", "brooding"), gems=("tension", "sadness")
)


@dataclass(frozen=True)
class SegmentPlan:
    start_ms: int
    end_ms: int
    labels: Labels | None = None


# 구간의 표. 길이는 8.5초부터 38.5초까지 서로 다르다. 곡의 맨 앞(0 ~ 2,000), 가운데 한 토막
# (126,500 ~ 141,000), 맨 뒤(316,500 ~ 335,539)는 어느 구간에도 넣지 않는다.
SEGMENTS = (
    SegmentPlan(2_000, 24_000, LABELS_MELANCHOLIC),
    SegmentPlan(24_000, 55_500),
    SegmentPlan(55_500, 81_000),
    SegmentPlan(81_000, 118_000, LABELS_DREAMY),
    SegmentPlan(118_000, 126_500),
    SegmentPlan(141_000, 175_000, LABELS_BROODING),
    SegmentPlan(175_000, 203_500),
    SegmentPlan(203_500, 240_000),
    SegmentPlan(240_000, 278_000, LABELS_MELANCHOLIC),
    SegmentPlan(278_000, 316_500),
)


def segment_id(number: int) -> str:
    """구간의 ID. number는 1부터 센다. 묶음 안에서 겹치지 않는다."""
    return f"{SAMPLE_TRACK.id}_seg_{number:02d}"


def _segment_line(number: int, plan: SegmentPlan) -> dict[str, Any]:
    """구간 한 줄. 키의 순서는 docs/AI_CONTRACT.md 3.3절의 표와 같다.

    라벨이 없는 구간에는 라벨의 키를 적지 않는다.
    """
    line: dict[str, Any] = {
        "id": segment_id(number),
        "track_id": SAMPLE_TRACK.id,
        "start_ms": plan.start_ms,
        "end_ms": plan.end_ms,
    }
    if plan.labels is not None:
        line["valence"] = plan.labels.valence
        line["arousal"] = plan.labels.arousal
        line["tags"] = list(plan.labels.tags)
        line["gems"] = list(plan.labels.gems)
    return line


def build_bundle() -> bytes:
    """예시 음악 묶음 zip을 메모리에서 만든다."""
    manifest = {
        "bundle_type": "music",
        "schema_version_no": SCHEMA_VERSION_NO,
        "created_at": CREATED_AT,
        "embedding_models": [{"name": MODEL_NAME, "dim": MODEL_DIM}],
        "files": {
            "tracks": TRACKS_FILE,
            "segments": SEGMENTS_FILE,
            "embeddings": {MODEL_NAME: EMBEDDINGS_FILE},
        },
    }
    segment_lines = [_segment_line(number, plan) for number, plan in enumerate(SEGMENTS, start=1)]
    segment_ids = [line["id"] for line in segment_lines]
    vectors = placeholder_vectors(SAMPLE_TRACK.id, len(segment_ids))

    entries = (
        (MANIFEST_FILE, manifest_bytes(manifest)),
        (TRACKS_FILE, jsonl_bytes([asdict(SAMPLE_TRACK)])),
        (SEGMENTS_FILE, jsonl_bytes(segment_lines)),
        (EMBEDDINGS_FILE, parquet_bytes(segment_ids, vectors)),
    )
    return zip_bytes(entries)


# --- 진입점 -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Args:
    out: Path


def parse_args(argv: Sequence[str] | None) -> Args:
    parser = argparse.ArgumentParser(
        prog="python scripts/make_sample_music_bundle.py",
        description=(
            "예시 곡 하나(sample_moonlight_sonata)에 test-random 모델의 무작위 벡터를 담은 "
            "예시 음악 묶음 zip을 만든다(D-65). 음원 파일을 읽지 않고 네트워크를 쓰지 않는다."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="만들 zip의 경로. 기본값은 레포 최상위의 samples/sample-music.zip이다.",
    )
    namespace = parser.parse_args(argv)
    return Args(out=namespace.out)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    data = build_bundle()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(f"{args.out}: 곡 1개({SAMPLE_TRACK.id}), 구간 {len(SEGMENTS)}개, {len(data):,}바이트")
    print(
        f"음원 저장소의 {AUDIO_PREFIX}{SAMPLE_TRACK.audio_file}에 음원이 있어야 이 묶음이 적재된다."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
