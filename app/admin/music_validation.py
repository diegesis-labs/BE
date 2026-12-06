"""읽은 음악 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 3절과 5절, ADR-061, ADR-065, ADR-066).

BundleReader가 읽은 묶음(ReadBundle)을 받아 규격에 맞는지 검사하고, 맞으면 저장할 곡들
(TrackToStore)을 돌려준다. 어긋난 곳은 모두 모아 오류 목록으로 돌려준다. 검사의 순서는 E5 문서
S5.3의 그림과 같다.

1. 종류와 버전. 음악 묶음이 아니거나 받는 규격 버전 번호가 아니면 manifest.json의 오류 하나로
   끝낸다.
2. manifest.json. 필수 필드와 타입, 등록된 임베딩 모델과의 대조, files와 embedding_models의 짝.
3. tracks.jsonl. 곡이 하나 이상인가, 필수 필드와 타입, 곡 ID와 음원 파일 이름의 형식, ID의 중복,
   artist·license·attribution이 비어 있지 않은가, duration_ms의 범위, 저장할 수 없는 글자.
4. 음원 파일 이름. 묶음 안의 두 곡이 같은 파일을 가리키는가, 이미 적재된 곡의 파일 이름이
   바뀌었는가, 이미 적재된 다른 곡의 파일을 가리키는가(ADR-061, ADR-065).

지금 이 모듈은 위의 네 단계를 검사한다. 구간(segments.jsonl), 벡터 파일, 정규화, 무시한 필드는
검사하지 않으며, 결과의 곡마다 segments는 빈 튜플이다. 음원이 저장소에 있는지는 이 모듈이 아니라
service가, 검증 오류가 없을 때에만 확인한다(ADR-065).

두 묶음이 함께 쓰는 검사(1번, 필드와 타입, 저장할 수 없는 글자, 임베딩 모델의 대조와 파일의 짝,
읽지 못한 파일을 다루는 일)는 공통 모듈 app/admin/validation_common.py의 것을 쓴다(ADR-066). 공통
모듈이 지키는 것(순수 함수, 오류를 모으는 방법, reason에 적는 것)은 이 모듈에도 그대로 적용된다.

지키는 것:

- app/의 모듈 가운데 app/core/ports.py와 공통 모듈만 import한다. 책 묶음의 검증
  (app/admin/validation.py)은 import하지 않는다(ADR-066).
- 이미 적재된 곡은 인자로만 받는다. 데이터베이스와 저장소를 읽지 않는다.
- 받는 규격 버전 번호는 인자로만 받고 코드에 적지 않는다(ADR-049).
- 1번에서 끝나는 경우만 빼고 오류를 모두 모으며, 수를 자르지 않는다(ADR-044).
- 고칠 곳 하나가 오류 하나로 보이게 한다. 한 필드가 어긋나면 그 필드의 오류만 내고, id가 겹친
  곡은 뒤의 줄에 오류 하나를 내며, 형식이 틀린 audio_file로는 같은 파일인지를 견주지 않는다.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from app.admin.validation_common import (
    MANIFEST_FILE,
    STRING,
    BundleChecker,
    IgnoredField,
    ModelFile,
    ModelList,
    NormalizedEmbeddings,
    Report,
    as_object,
    kind_or_version_error,
    required,
    required_int,
    required_object,
    required_str,
    required_text,
    show,
)
from app.core.ports import (
    BundleError,
    EmbeddingModelInfo,
    JsonLine,
    LoadedTrack,
    ReadBundle,
    TrackToStore,
)

MUSIC_BUNDLE_TYPE = "music"
_MUSIC_BUNDLE_NAME = "음악 묶음"
# 벡터 파일이 가리키는 것의 낱말. 공통 모듈의 reason에 쓰인다.
_SEGMENT_NOUN = "구간"
# 곡의 ID와 음원 파일의 이름(docs/AI_CONTRACT.md 3.2절, ADR-061, ADR-062). fullmatch로 쓴다.
# `$`는 끝의 줄바꿈 하나를 받아 주기 때문이다. 두 형식 모두 U+0000과 서로게이트를 받지 않으므로
# 저장할 수 없는 글자를 따로 검사하지 않는다.
TRACK_ID_PATTERN = re.compile(r"[a-z0-9_-]{1,64}")
AUDIO_FILE_PATTERN = re.compile(r"[a-z0-9_.-]{1,100}")
# 음원의 키는 이 접두 뒤에 음원 파일의 이름을 붙인 값이다(ADR-062).
AUDIO_PREFIX = "audio/"
# duration_ms, start_ms, end_ms의 상한. 컬럼이 32비트 정수이기 때문이다(ADR-065).
MAX_MS = 2_147_483_647


@dataclass(frozen=True)
class ReferencedTracks:
    """묶음의 곡 파일에 적힌 곡 ID와 음원 키. 이미 적재된 곡을 물을 때 넘기는 값이다(ADR-065).

    처음 나온 줄의 순서이며 같은 값은 한 번씩이다.
    """

    track_ids: tuple[str, ...]
    storage_keys: tuple[str, ...]


def referenced_tracks(bundle: ReadBundle) -> ReferencedTracks:
    """manifest.json의 files.tracks에 적힌 파일에서 문자열로 읽히는 id와 audio_file을 모은다.

    부르는 쪽(service)은 bundle.manifest_read가 참일 때에만 부른다. 음원 키는 audio/ 뒤에
    audio_file을 붙인 값이다. 형식은 검사하지 않고 예외를 던지지 않는다. 어느 파일인지 알 수 없거나
    어댑터가 그 파일을 읽지 못했으면 빈 값이고, 객체가 아닌 줄은 건너뛴다. 한 줄의 id와 audio_file은
    따로 본다. id가 문자열이 아닌 줄의 audio_file도 문자열이면 담는다.
    """
    track_ids: dict[str, None] = {}
    storage_keys: dict[str, None] = {}
    for item in _track_items(bundle):
        track_id = item.get("id")
        if isinstance(track_id, str):
            track_ids[track_id] = None
        audio_file = item.get("audio_file")
        if isinstance(audio_file, str):
            storage_keys[AUDIO_PREFIX + audio_file] = None
    return ReferencedTracks(track_ids=tuple(track_ids), storage_keys=tuple(storage_keys))


def _track_items(bundle: ReadBundle) -> list[Mapping[str, object]]:
    """files.tracks에 적힌 파일의 줄 가운데 객체인 것. 줄 번호의 순서다."""
    manifest = bundle.manifest
    files = (
        cast("Mapping[str, object]", manifest).get("files") if isinstance(manifest, dict) else None
    )
    name = cast("Mapping[str, object]", files).get("tracks") if isinstance(files, dict) else None
    lines = bundle.jsonl_files.get(name) if isinstance(name, str) else None
    return [
        cast("Mapping[str, object]", line.value)
        for line in sorted(lines or (), key=lambda line: line.line_no)
        if isinstance(line.value, dict)
    ]


@dataclass(frozen=True)
class MusicValidation:
    """검증의 결과.

    - tracks는 저장할 곡들이며 묶음의 줄 순서다. 이 로직이 찾은 오류나 읽기의 오류
      (ReadBundle.errors)가 하나라도 있으면 None이다.
    - track_line_nos는 곡 ID에서 tracks.jsonl의 줄 번호로 간다. 형식에 맞고 처음 나온 곡 ID만
      담는다. service가 "음원이 저장소에 없다"는 오류를 그 곡의 줄에 올릴 때 쓴다.
    - tracks_file은 manifest.json의 files.tracks에 적힌 이름이다. 알 수 없으면(1번에서 끝났거나
      files.tracks를 읽을 수 없으면) 빈 문자열이다.
    - errors는 이 로직이 찾은 오류다. 읽기의 오류는 넣지 않는다. 합치는 것은 부르는 쪽의 일이다.
    - ignored_fields는 규격에 없는 필드이고, normalized_embeddings는 정규화한 벡터가 있는 벡터
      파일과 그 수다. 지금은 모으지 않으므로 빈 튜플이다.
    - stopped는 종류나 버전을 받을 수 없어 1번에서 끝났는지다. 참이면 errors는 manifest.json의 오류
      하나이고 나머지 파일은 검사하지 않았다.
    """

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
    """읽은 음악 묶음을 검증한다. 부르는 쪽은 bundle.manifest_read가 참일 때에만 부른다.

    registered_models는 등록된 임베딩 모델이며, 이름과 차원을 글자 그대로 견준다(ADR-043).
    accepted_schema_version_no는 받는 음악 묶음의 규격 버전 번호다(ADR-049). loaded_tracks는 이미
    적재된 곡의 ID와 음원 키이며, 음원 파일 이름을 견주는 데 쓴다(ADR-061, ADR-065).
    """
    stop = kind_or_version_error(
        bundle.manifest,
        bundle_type=MUSIC_BUNDLE_TYPE,
        bundle_name=_MUSIC_BUNDLE_NAME,
        accepted=accepted_schema_version_no,
    )
    if stop is not None:
        return MusicValidation(
            tracks=None,
            track_line_nos={},
            tracks_file="",
            errors=(stop,),
            ignored_fields=(),
            normalized_embeddings=(),
            stopped=True,
        )
    checker = _MusicChecker(bundle, registered_models, loaded_tracks)
    tracks = checker.check_music(cast("Mapping[str, object]", bundle.manifest))
    errors = tuple(checker.errors)
    return MusicValidation(
        tracks=None if errors or bundle.errors else tracks,
        track_line_nos=dict(checker.track_line_nos),
        tracks_file=checker.tracks_file,
        errors=errors,
        ignored_fields=checker.ignored_fields(),
        normalized_embeddings=checker.normalized_embeddings(),
    )


@dataclass(frozen=True)
class _MusicFiles:
    """manifest.json의 files를 읽은 것. 어느 파일인지 알 수 없으면 None이다.

    models는 embedding_models에서 이름을 읽은 모델 가운데 files.embeddings에 파일 이름이 문자열로
    적힌 것이다. 모델의 이름에서 검사할 벡터 파일로 가며, embedding_models에 적힌 순서다.
    """

    tracks: str | None
    segments: str | None
    models: Mapping[str, ModelFile]


@dataclass(frozen=True)
class _AudioFileUser:
    """묶음 안에서 음원 파일 하나를 처음 가리킨 곡. written_id는 그 줄에 적힌 id이며 문자열이
    아닐 수 있다."""

    line_no: int
    written_id: object


class _MusicChecker(BundleChecker):
    """종류와 버전을 통과한 음악 묶음 하나를 검사한다.

    오류, 규격에 없는 필드, 정규화한 수를 모으는 방법은 공통 모듈의 BundleChecker를 따른다.
    """

    def __init__(
        self,
        bundle: ReadBundle,
        registered_models: Sequence[EmbeddingModelInfo],
        loaded_tracks: Sequence[LoadedTrack],
    ) -> None:
        super().__init__(bundle, registered_models, noun=_SEGMENT_NOUN)
        # 이미 적재된 곡의 ID에서 음원 키로, 음원 키에서 곡의 ID로 간다. 받은 목록은 바꾸지 않는다.
        self._loaded_key_of = {track.id: track.storage_key for track in loaded_tracks}
        self._loaded_owner_of = {track.storage_key: track.id for track in loaded_tracks}
        # 형식에 맞고 처음 나온 곡 ID에서 그 줄 번호로 간다. 겹친 ID를 찾는 데에도 쓴다.
        self.track_line_nos: dict[str, int] = {}
        self.tracks_file = ""

    def check_music(self, manifest: Mapping[str, object]) -> tuple[TrackToStore, ...] | None:
        """묶음 전체를 검사하고, 모든 곡을 읽었고 곡마다 오류가 없으면 곡들을 돌려준다.

        오류가 있는지는 errors로 본다. 오류가 있어도 곡들을 돌려줄 수 있으므로 부르는 쪽이 가른다.
        """
        report = self.reporter(MANIFEST_FILE)
        required(manifest, "created_at", "created_at", STRING, report)
        models = self.check_embedding_models(manifest, report)
        files = self._check_music_files(manifest, models, report)
        if files.tracks is None:
            return None
        self.tracks_file = files.tracks
        return self._check_tracks(files.tracks)

    # --- manifest.json ------------------------------------------------------------------

    def _check_music_files(
        self, manifest: Mapping[str, object], models: ModelList, report: Report
    ) -> _MusicFiles:
        files = required_object(manifest, "files", "files", report)
        if files is None:
            return _MusicFiles(tracks=None, segments=None, models={})
        tracks = required_str(files, "tracks", "files.tracks", report)
        segments = required_str(files, "segments", "files.segments", report)
        model_files = self.check_embedding_files(files, models, report)
        return _MusicFiles(tracks=tracks, segments=segments, models=model_files)

    # --- tracks.jsonl -------------------------------------------------------------------

    def _check_tracks(self, name: str) -> tuple[TrackToStore, ...] | None:
        """곡 파일을 검사한다. 모든 줄을 읽었고 모든 곡이 맞으면 곡들을 줄 순서로 돌려준다.

        곡이 하나도 없으면 그 파일의 line_no 없는 오류 하나를 낸다(ADR-065). 어댑터가 읽지 못한
        파일이나, 어댑터가 읽지 못한 줄만 있는 파일에는 그 오류를 내지 않는다. 어댑터가 이미 그
        오류를 올렸다.
        """
        lines = self.read_lines(name)
        if lines is None:
            return None
        unread = self.unread_line_nos(name)
        if not lines and not unread:
            self.reporter(name)("곡이 하나도 없습니다. 음악 묶음에는 곡이 하나 이상 있어야 합니다.")
            return None
        file_users: dict[str, _AudioFileUser] = {}
        tracks: list[TrackToStore] = []
        for line in sorted(lines, key=lambda line: line.line_no):
            track = self._check_track_line(name, line, file_users)
            if track is not None:
                tracks.append(track)
        if len(tracks) != len(lines) or unread:
            return None
        return tuple(tracks)

    def _check_track_line(
        self, name: str, line: JsonLine, file_users: dict[str, _AudioFileUser]
    ) -> TrackToStore | None:
        """곡 한 줄을 검사하고, 줄에 오류가 없으면 그 곡을 돌려준다.

        필드는 규격의 순서(id, title, artist, duration_ms, audio_file, license, attribution)로 본 뒤
        음원 파일 이름을 견준다. id가 앞의 줄과 겹친 곡은 그 오류 하나만 내고 음원 파일 이름을
        견주지 않는다. 겹친 줄은 앞의 곡을 다시 적은 것이어서, 견주면 따라 나오는 오류가 된다.
        """
        report = self.reporter(name, line.line_no)
        errors_before = len(self.errors)
        item = as_object(line.value, "곡", report)
        if item is None:
            return None
        written_id = item.get("id")
        repeated = isinstance(written_id, str) and written_id in self.track_line_nos
        track_id = self._check_track_id(item, line.line_no, report)
        title = required_text(item, "title", "title", report)
        artist = _non_empty_text(item, "artist", report)
        duration_ms = _duration_ms(item, report)
        audio_file = _audio_file(item, report)
        license_name = _non_empty_text(item, "license", report)
        attribution = _non_empty_text(item, "attribution", report)
        if audio_file is not None and not repeated:
            self._check_audio_file_users(
                audio_file, line.line_no, written_id, track_id, file_users, report
            )
        if (
            len(self.errors) > errors_before
            or track_id is None
            or title is None
            or artist is None
            or duration_ms is None
            or audio_file is None
            or license_name is None
            or attribution is None
        ):
            return None
        return TrackToStore(
            id=track_id,
            title=title,
            artist=artist,
            duration_ms=duration_ms,
            license=license_name,
            attribution=attribution,
            storage_key=AUDIO_PREFIX + audio_file,
            segments=(),
        )

    def _check_track_id(
        self, item: Mapping[str, object], line_no: int, report: Report
    ) -> str | None:
        """곡의 id를 검사한다. 형식에 맞고 앞의 줄과 겹치지 않으면 그 id를 돌려준다.

        처음 본 id는 track_line_nos에 그 줄 번호와 함께 적는다. 겹친 id는 뒤의 줄에 오류 하나를 내고
        reason에 앞의 줄 번호를 적는다. 형식이 틀린 id는 그 오류 하나만 낸다.
        """
        track_id = required_str(item, "id", "id", report)
        if track_id is None:
            return None
        if TRACK_ID_PATTERN.fullmatch(track_id) is None:
            report(
                f"id({show(track_id)})가 곡 ID의 형식에 맞지 않습니다. "
                "영소문자, 숫자, 밑줄, 하이픈으로 된 64자 이하여야 합니다."
            )
            return None
        first_line_no = self.track_line_nos.get(track_id)
        if first_line_no is not None:
            report(
                f"id({show(track_id)})가 {first_line_no}번째 줄의 곡과 중복됩니다. "
                "곡의 id는 묶음 안에서 겹치지 않아야 합니다."
            )
            return None
        self.track_line_nos[track_id] = line_no
        return track_id

    # --- 음원 파일 이름 -----------------------------------------------------------------

    def _check_audio_file_users(
        self,
        audio_file: str,
        line_no: int,
        written_id: object,
        track_id: str | None,
        file_users: dict[str, _AudioFileUser],
        report: Report,
    ) -> None:
        """형식에 맞는 audio_file을 묶음의 앞의 곡들과 이미 적재된 곡들에 견준다.

        - 묶음의 앞의 줄이 같은 파일을 가리키면 이 줄에 오류를 내고 reason에 앞의 곡을 적는다.
          같은 파일을 세 곡이 가리키면 둘째와 셋째 줄에 하나씩이며, 둘 다 처음 가리킨 곡을 적는다.
        - 이미 적재된 같은 ID의 곡의 음원 키가 다르면 reason에 기존의 파일 이름을 적는다(ADR-061).
        - 이미 적재된 다른 ID의 곡이 같은 음원 키를 쓰면 reason에 그 곡의 ID를 적는다(ADR-065).

        이미 적재된 곡과는 형식에 맞는 곡 ID(track_id)가 있을 때에만 견준다. 이미 적재된 곡의 ID는
        언제나 형식에 맞으므로, 형식이 틀린 id는 대개 적재된 곡의 ID를 잘못 적은 것이다.
        """
        earlier = file_users.get(audio_file)
        if earlier is None:
            file_users[audio_file] = _AudioFileUser(line_no=line_no, written_id=written_id)
        else:
            who = f"{earlier.line_no}번째 줄의 곡"
            if isinstance(earlier.written_id, str):
                who = f"{who} {show(earlier.written_id)}"
            report(
                f"audio_file({show(audio_file)})을 {who}도 가리킵니다. "
                "두 곡이 같은 음원 파일을 가리킬 수 없습니다."
            )
        if track_id is None:
            return
        storage_key = AUDIO_PREFIX + audio_file
        loaded_key = self._loaded_key_of.get(track_id)
        if loaded_key is not None and loaded_key != storage_key:
            report(
                f"이미 적재된 곡 {show(track_id)}의 음원 파일({show(_file_name(loaded_key))})과 "
                f"다른 audio_file({show(audio_file)})을 적었습니다. 한 번 적재한 곡의 음원은 바꿀 "
                "수 없습니다. 음원을 바꾸려면 새 곡 ID로 올립니다."
            )
        owner = self._loaded_owner_of.get(storage_key)
        if owner is not None and owner != track_id:
            report(
                f"audio_file({show(audio_file)})은 이미 적재된 다른 곡 {show(owner)}의 음원 "
                "파일입니다. 두 곡이 같은 음원 파일을 가리킬 수 없습니다."
            )


# --- 곡의 필드 하나 -----------------------------------------------------------------------


def _non_empty_text(item: Mapping[str, object], key: str, report: Report) -> str | None:
    """빈 문자열을 받지 않는 저장하는 필수 문자열(artist, license, attribution).

    없거나, 문자열이 아니거나, 저장할 수 없는 글자가 있거나, 빈 문자열이면 오류 하나를 내고 None을
    돌려준다. 값이 무엇인지는 검사하지 않는다(D-62).
    """
    value = required_text(item, key, key, report)
    if value == "":
        report(f"{key}에 빈 문자열을 적었습니다. 비어 있지 않은 값을 적어야 합니다.")
        return None
    return value


def _duration_ms(item: Mapping[str, object], report: Report) -> int | None:
    """duration_ms. 1 이상 MAX_MS 이하의 정수여야 한다(ADR-065). true는 정수로 받지 않는다."""
    duration_ms = required_int(item, "duration_ms", "duration_ms", report)
    if duration_ms is not None and not 1 <= duration_ms <= MAX_MS:
        report(f"duration_ms({show(duration_ms)})가 1 이상 {MAX_MS:,} 이하가 아닙니다.")
        return None
    return duration_ms


def _audio_file(item: Mapping[str, object], report: Report) -> str | None:
    """audio_file. 폴더 없는 음원 파일의 이름이며 AUDIO_FILE_PATTERN에 맞아야 한다(ADR-062)."""
    audio_file = required_str(item, "audio_file", "audio_file", report)
    if audio_file is not None and AUDIO_FILE_PATTERN.fullmatch(audio_file) is None:
        report(
            f"audio_file({show(audio_file)})이 음원 파일 이름의 형식에 맞지 않습니다. 폴더 없이 "
            "영소문자, 숫자, 밑줄, 하이픈, 마침표로 된 100자 이하의 이름을 적습니다."
        )
        return None
    return audio_file


def _file_name(storage_key: str) -> str:
    """음원 키에서 음원 파일의 이름. reason에 적는 데 쓴다."""
    return storage_key.removeprefix(AUDIO_PREFIX)
