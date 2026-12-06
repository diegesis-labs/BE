"""음악 묶음의 테스트가 함께 쓰는 도우미.

- MusicBundleDraft, normal_music_bundle(), old_music_bundle(): docs/backlog/epic-5/testcase.md
  머리의 "정상 묶음"과 "옛 묶음"을, 테스트가 한 곳씩 바꿔 쓸 수 있는 보통의 dict와 list로 만든다.
- music_to_read_bundle(): 초안을 "오류 없이 읽힌" ReadBundle(app/core/ports.py)로 바꾼다. 검증
  로직과 service의 테스트가 zip 없이 쓴다.
- music_to_zip_bytes(): 초안을 묶음 파일(zip)의 바이트로 바꾼다. 어댑터와 router의 테스트가 쓴다.
- normal_audio_keys(): 정상 묶음의 곡들의 음원 키. 가짜 저장소가 가지고 있는 키다.

ReadBundle과 zip, JSONL, Parquet의 바이트를 만드는 일은 책 묶음의 도우미(tests/support/bundles.py)의
as_read_bundle()과 as_zip_bytes()가 한다. 벡터의 값은 tests/support/music.py의 normal_tracks()와
old_tracks()의 같은 구간의 벡터와 같다.

도우미가 지키는 약속은 tests/support/test_music_bundles.py가 본다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.core.ports import BundleError, ReadBundle
from tests.support.bundles import as_read_bundle, as_zip_bytes, file_name_in_manifest, unit_vector

TRACKS_FILE = "tracks.jsonl"
SEGMENTS_FILE = "segments.jsonl"

# 두 번째 모델부터는 벡터의 seed에 모델의 순번마다 이만큼 더한다. 첫 모델의 벡터가
# normal_tracks()와 old_tracks()의 벡터와 같고, 모델마다 벡터가 다르게 하기 위해서다.
_MODEL_SEED_STEP = 100_000


def segment_vector_file_name(model_name: str) -> str:
    """정상 묶음이 그 모델의 구간 벡터를 담는 파일의 이름(docs/AI_CONTRACT.md 3.4절)."""
    return f"segment_embeddings.{model_name}.parquet"


@dataclass
class MusicBundleDraft:
    """테스트가 한 곳씩 바꿔 쓰는 음악 묶음의 초안. 바꿀 수 있는 보통의 dict와 list로 되어 있다.

    - manifest: manifest.json의 JSON 값. 보통은 dict이며, 다른 모양으로 바꿔 끼울 수 있다.
    - tracks, segments: tracks.jsonl과 segments.jsonl의 줄마다의 JSON 값. n번째 항목이 n번째 줄이다.
    - vectors: 벡터 파일의 이름에서 (구간 ID, 값들)의 목록으로 간다.
    """

    manifest: Any
    tracks: list[Any]
    segments: list[Any]
    vectors: dict[str, list[tuple[Any, list[Any]]]]

    @property
    def tracks_file(self) -> str:
        """곡 파일의 이름. manifest의 files.tracks가 문자열이면 그 값이고, 아니면 기본값이다."""
        return file_name_in_manifest(self.manifest, "tracks", TRACKS_FILE)

    @property
    def segments_file(self) -> str:
        """구간 파일의 이름. manifest의 files.segments가 문자열이면 그 값이고, 아니면 기본값이다."""
        return file_name_in_manifest(self.manifest, "segments", SEGMENTS_FILE)


# 정상 묶음의 곡. (id, title, artist, duration_ms, license, attribution). 음원 파일의 이름은
# `<곡 ID>.mp3`다.
_NORMAL_TRACKS: tuple[tuple[str, str, str, int, str, str], ...] = (
    (
        "track_a",
        "Quiet Streets",
        "Example Artist",
        180000,
        "CC BY 4.0",
        "Quiet Streets by Example Artist, CC BY 4.0",
    ),
    (
        "track_b",
        "Moonlight Sonata",
        "Example Pianist",
        240000,
        "Public Domain",
        "Moonlight Sonata, performed by Example Pianist",
    ),
    (
        "track_c",
        "Empty Room",
        "Example Artist",
        60000,
        "CC0 1.0",
        "Empty Room by Example Artist",
    ),
)

# 정상 묶음의 구간. (id, track_id, start_ms, end_ms, 벡터의 seed). track_c에는 구간이 없다.
_NORMAL_SEGMENTS: tuple[tuple[str, str, int, int, int], ...] = (
    ("a1", "track_a", 0, 40000, 7101),
    ("a2", "track_a", 40000, 95000, 7102),
    ("b1", "track_b", 10000, 70000, 7201),
)

# 옛 묶음의 구간. 곡은 track_a 하나다.
_OLD_SEGMENTS: tuple[tuple[str, str, int, int, int], ...] = (
    ("old1", "track_a", 0, 30000, 7301),
    ("old2", "track_a", 30000, 60000, 7302),
    ("old3", "track_a", 100000, 170000, 7303),
)


def _a2_labels() -> dict[str, Any]:
    """정상 묶음에서 평가 라벨을 담은 구간(a2)의 라벨. 부를 때마다 새 목록이다."""
    return {"valence": 0.25, "arousal": -0.5, "tags": ["calm", "soft"], "gems": ["peacefulness"]}


def normal_music_bundle(
    models: Sequence[tuple[str, int]] = (("muq-mulan", 512),),
) -> MusicBundleDraft:
    """testcase.md 머리의 "정상 묶음"을 적힌 값 그대로 만든다. 부를 때마다 새 객체를 돌려준다.

    - 곡은 track_a, track_b, track_c다. track_c에는 구간이 없다.
    - 구간은 a1, a2, b1이다. a2만 평가 라벨 네 필드를 담고, 나머지 구간은 라벨의 필드를 적지 않는다.
    - models는 (모델 이름, 차원)의 목록이다. 그 모델들로 manifest의 embedding_models와
      files.embeddings를 채우고, 모델마다 벡터 파일 하나에 구간마다 길이가 1인 벡터 하나를 담는다.
      벡터의 값은 32비트 실수로 나타낼 수 있는 값이라, 벡터 파일에 32비트로 써도 바뀌지 않는다.
    """
    tracks: list[Any] = [_track_line(*track) for track in _NORMAL_TRACKS]
    segments: list[Any] = [_segment_line(*segment[:4]) for segment in _NORMAL_SEGMENTS]
    segments[1].update(_a2_labels())
    return MusicBundleDraft(
        manifest=_manifest(models),
        tracks=tracks,
        segments=segments,
        vectors=_vectors(_NORMAL_SEGMENTS, models),
    )


def old_music_bundle() -> MusicBundleDraft:
    """testcase.md 머리의 "옛 묶음"을 만든다. 정상 묶음보다 먼저 올리는 묶음이다.

    track_a 하나만 담는다. 제목은 `Quiet Streets (draft)`, 길이는 170000이고 나머지 곡 정보는 정상
    묶음의 track_a와 같다. 구간은 old1, old2, old3이며 평가 라벨이 없고, 벡터는 muq-mulan(512)
    하나다. manifest.json은 정상 묶음과 같다. 부를 때마다 새 객체를 돌려준다.
    """
    _, _, artist, _, license_name, attribution = _NORMAL_TRACKS[0]
    models = (("muq-mulan", 512),)
    return MusicBundleDraft(
        manifest=_manifest(models),
        tracks=[
            _track_line(
                "track_a", "Quiet Streets (draft)", artist, 170000, license_name, attribution
            )
        ],
        segments=[_segment_line(*segment[:4]) for segment in _OLD_SEGMENTS],
        vectors=_vectors(_OLD_SEGMENTS, models),
    )


def _manifest(models: Sequence[tuple[str, int]]) -> dict[str, Any]:
    return {
        "bundle_type": "music",
        "schema_version_no": 1,
        "created_at": "2026-12-10T09:00:00Z",
        "embedding_models": [{"name": name, "dim": dim} for name, dim in models],
        "files": {
            "tracks": TRACKS_FILE,
            "segments": SEGMENTS_FILE,
            "embeddings": {name: segment_vector_file_name(name) for name, _ in models},
        },
    }


def _track_line(
    track_id: str,
    title: str,
    artist: str,
    duration_ms: int,
    license_name: str,
    attribution: str,
) -> dict[str, Any]:
    return {
        "id": track_id,
        "title": title,
        "artist": artist,
        "duration_ms": duration_ms,
        "audio_file": f"{track_id}.mp3",
        "license": license_name,
        "attribution": attribution,
    }


def _segment_line(segment_id: str, track_id: str, start_ms: int, end_ms: int) -> dict[str, Any]:
    return {"id": segment_id, "track_id": track_id, "start_ms": start_ms, "end_ms": end_ms}


def _vectors(
    segments: Sequence[tuple[str, str, int, int, int]], models: Sequence[tuple[str, int]]
) -> dict[str, list[tuple[Any, list[Any]]]]:
    return {
        segment_vector_file_name(name): [
            (segment_id, unit_vector(dim, seed=seed + _MODEL_SEED_STEP * model_no))
            for segment_id, _, _, _, seed in segments
        ]
        for model_no, (name, dim) in enumerate(models)
    }


def normal_audio_keys() -> set[str]:
    """정상 묶음의 곡 셋의 음원 키(`audio/<audio_file>`). 부를 때마다 새 집합이다."""
    return {"audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"}


def music_to_read_bundle(
    draft: MusicBundleDraft, *, errors: Sequence[BundleError] = ()
) -> ReadBundle:
    """초안을 "오류 없이 읽힌" ReadBundle로 바꾼다.

    - tracks와 segments의 n번째 항목은 line_no n이다. 두 파일의 이름은 draft.tracks_file과
      draft.segments_file이고, 벡터 파일의 이름은 draft.vectors의 키 그대로다.
    - errors를 넘기면 그대로 담는다.
    - 초안을 깊이 복사해 담으므로, 만든 뒤에 초안을 바꿔도 ReadBundle은 바뀌지 않는다.
    """
    return as_read_bundle(
        draft.manifest,
        {draft.tracks_file: draft.tracks, draft.segments_file: draft.segments},
        draft.vectors,
        errors=errors,
    )


def music_to_zip_bytes(
    draft: MusicBundleDraft,
    *,
    float_type: Literal["float32", "float64"] = "float32",
    overrides: Mapping[str, bytes | None] | None = None,
    extra: Mapping[str, bytes] | None = None,
) -> bytes:
    """초안을 묶음 파일(zip)의 바이트로 만든다. 항목은 모두 zip의 최상위에 deflate로 담는다.

    항목은 manifest.json, draft.tracks_file, draft.segments_file, draft.vectors의 키의 순서다.
    float_type, overrides, extra는 책 묶음의 to_zip_bytes()와 같다. 없는 항목을 overrides에 적거나
    있는 항목을 extra에 적으면 실패하고, JSON에 쓸 수 없는 값(NaN, 무한대)이 초안에 있으면
    ValueError다. 초안은 바꾸지 않는다.
    """
    return as_zip_bytes(
        draft.manifest,
        {draft.tracks_file: draft.tracks, draft.segments_file: draft.segments},
        draft.vectors,
        float_type=float_type,
        overrides=overrides,
        extra=extra,
    )
