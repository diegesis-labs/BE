"""읽은 음악 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 3절과 5절, ADR-061, ADR-065, ADR-066)."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.admin.validation_common import IgnoredField, NormalizedEmbeddings
from app.core.ports import BundleError, EmbeddingModelInfo, LoadedTrack, ReadBundle, TrackToStore

MUSIC_BUNDLE_TYPE = "music"
TRACK_ID_PATTERN = re.compile(r"[a-z0-9_-]{1,64}")
AUDIO_FILE_PATTERN = re.compile(r"[a-z0-9_.-]{1,100}")
AUDIO_PREFIX = "audio/"
MAX_MS = 2_147_483_647


@dataclass(frozen=True)
class ReferencedTracks:
    track_ids: tuple[str, ...]
    storage_keys: tuple[str, ...]


def referenced_tracks(bundle: ReadBundle) -> ReferencedTracks:
    raise NotImplementedError


@dataclass(frozen=True)
class MusicValidation:
    tracks: tuple[TrackToStore, ...] | None
    track_line_nos: Mapping[str, int]
    tracks_file: str
    errors: tuple[BundleError, ...]
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]
    stopped: bool = False


def validate_music_bundle(
    bundle: ReadBundle,
    *,
    registered_models: Sequence[EmbeddingModelInfo],
    accepted_schema_version_no: int,
    loaded_tracks: Sequence[LoadedTrack],
) -> MusicValidation:
    raise NotImplementedError
