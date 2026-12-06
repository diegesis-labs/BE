"""묶음 적재의 규칙(E3 S3.4, E5 S5.4). 동작 순서는 docs/API.md 4.9절의 두 그림과 같다.

1. 묶음을 읽는다(BundleReader). manifest.json을 읽지 못했으면 무엇을 검사할지 알 수 없으므로, 읽기의
   오류만으로 BUNDLE_INVALID를 올린다. 검증하지 않고 저장소도 부르지 않는다.
2. 묶음의 종류를 가른다. manifest.json이 객체이고 bundle_type이 "music"이면 음악 묶음의 길로 가고,
   그 밖의 모든 경우는 책 묶음의 길로 간다. 모르는 종류는 책 묶음 검증이 manifest.json의 오류 하나로
   거부한다.

책 묶음의 길:

3. 등록된 임베딩 모델을 저장소에서 읽는다. 적재할 때마다 읽고 담아 두지 않는다(ADR-043).
4. 읽은 묶음을 검증한다(validate_book_bundle). 읽기의 오류가 있어도 읽은 부분은 검증한다. 한 번
   올려서 고칠 곳을 모두 알 수 있어야 하기 때문이다(ADR-044). 다만 검증이 종류나 버전을 받을 수 없어
   멈췄으면 그 오류 하나로 BUNDLE_INVALID를 올린다. 나머지 파일은 검사하지 않는 파일이므로 그 읽기
   오류도 응답하지 않는다(E3 S3.3, docs/API.md 4.9절).
5. 읽기의 오류와 검증의 오류를 이 순서로 합친다. 읽기의 오류는 검증이 고른 것(read_errors)이다.
   어댑터는 묶음의 종류를 보지 않고 두 묶음의 키에 적힌 파일을 모두 읽지만, 그 종류의 규격에 없는
   키에만 적힌 파일은 무시한 필드의 파일이므로 그 읽기 오류로 거부하지 않는다(docs/AI_CONTRACT.md
   2절). 하나라도 있으면 BUNDLE_INVALID를 올리고 저장하지 않는다. 묶음의 일부만 저장하는 경로는
   없다(ADR-019). 오류의 수는 자르지 않는다.
6. 오류가 없으면 저장소에 새 버전으로 저장하고 결과를 돌려준다.

음악 묶음의 길:

3. 묶음에 적힌 곡 ID와 음원 키로 이미 적재된 곡을, 그리고 등록된 임베딩 모델을 MusicStore에서
   읽는다. 적재할 때마다 읽고 담아 두지 않는다(ADR-043).
4. 읽은 묶음을 검증한다(validate_music_bundle). 멈춘 경우와 오류를 합치는 방법은 책 묶음과 같다.
   읽기나 검증의 오류가 하나라도 있으면 음원 저장소에 요청하지 않는다. 규격이 틀린 묶음이 저장소의
   상태에 따라 500을 받으면 안 되기 때문이다(ADR-065).
5. 오류가 없으면 검증을 마친 곡들의 음원 키를 ObjectStorage에 한 번에 넘겨 없는 것을 받는다. 없는
   음원이 있으면 곡마다 곡 파일의 그 곡의 줄을 가리키는 오류를 줄 순서로 모두 담아 BUNDLE_INVALID를
   올리고 저장하지 않는다(ADR-061). 있는 곡만 저장하지 않는다(ADR-019).
6. 모두 있으면 MusicStore에 곡마다 새 버전으로 저장하고 결과를 돌려준다.

지키는 것:

- 포트(BundleReader, BookStore, MusicStore, ObjectStorage)와 검증 로직에만 기댄다. app/에서는
  app/core/와 app/admin/validation.py, app/admin/music_validation.py만 import하며, SQLAlchemy,
  app/books/, app/music/, app/adapters/를 모른다(ADR-048, ADR-066). 음원 저장소가 어떤 기술인지도
  모른다.
- 받는 규격 버전 번호는 책과 음악의 것을 따로 생성자로 받아 그대로 넘긴다. 설정을 읽지
  않는다(ADR-049).
- 읽기, 검증(곡 파일에서 곡 ID와 음원 키를 모으는 일을 포함한다), 음원의 확인은 이벤트 루프를
  막지 않도록 스레드에서 돌린다. 큰 묶음을 읽는 몇 초 동안이나 음원 저장소의 응답을 기다리는 동안
  다른 요청이 멈추면 안 되기 때문이다. 저장소(BookStore, MusicStore)는 이벤트 루프에서 부른다.
  데이터베이스 세션은 스레드를 넘지 않는다.
- 책 묶음의 길은 MusicStore와 ObjectStorage를 부르지 않는다. 음원 저장소의 설정이 비어 있어도 책
  묶음은 적재된다(ADR-064).
- 음원 저장소가 던진 예외(ObjectStorageError)와 저장 중에 난 예외는 잡지 않고 그대로 올린다. 묶음의
  문제가 아니므로 BUNDLE_INVALID로 바꾸지 않고, 음원이 없는 것으로 다루지도 않는다. 경로에서 500
  INTERNAL_ERROR가 되고 트랜잭션이 되돌려진다(ADR-061). 커밋하지 않는다. 트랜잭션의 경계는 요청의
  데이터베이스 세션이 정한다.
- 로그에는 책의 ID, 버전 번호, 수만 남긴다. 문장의 본문, 캡션, 곡의 제목과 저작자 표기, 음원 키,
  오류의 reason은 남기지 않는다. reason에는 묶음의 값이 들어 있을 수 있다.
- 응답에 담는 파일 이름, 필드 이름, reason은 UTF-8로 나타낼 수 있게 바꾼다. manifest.json의 이름과
  JSONL의 키에는 JSON의 이스케이프로 짝이 없는 서로게이트가 들어올 수 있으며, 그대로 담으면 응답을
  만들지 못해 500이 된다. 그 글자는 \\ud800 같은 글자로 적는다.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from app.admin.music_validation import (
    AUDIO_PREFIX,
    MUSIC_BUNDLE_TYPE,
    MusicValidation,
    referenced_tracks,
    validate_music_bundle,
)
from app.admin.validation import (
    BOOK_BUNDLE_TYPE,
    IgnoredField,
    NormalizedEmbeddings,
    validate_book_bundle,
)
from app.core.errors import AppError, DetailItems, ErrorKind
from app.core.ports import (
    BookStore,
    BundleError,
    BundleReader,
    MusicStore,
    ObjectStorage,
    ReadBundle,
    SavedTrackVersion,
    TrackToStore,
)

logger = logging.getLogger(__name__)

# 묶음 자체의 문제. detail은 _detail_item이 만드는 오류 항목의 목록이며, 그 모양을 OpenAPI 문서에도
# 싣는다(docs/API.md 4.9절, ADR-052). 적재 경로가 이 오류를 raises로 적는다.
BUNDLE_INVALID = ErrorKind(
    422,
    "BUNDLE_INVALID",
    "묶음이 규격에 맞지 않습니다.",
    when="올린 산출물 묶음이 규격에 어긋날 때. detail에 어긋난 곳을 모두 담는다",
    detail_items=DetailItems(
        "BundleInvalidDetail",
        {
            "title": "BundleInvalidDetail",
            "type": "object",
            "properties": {
                "file": {"title": "File", "type": "string"},
                "line_no": {"title": "Line No", "type": "integer"},
                "reason": {"title": "Reason", "type": "string"},
            },
            "required": ["file", "reason"],
        },
    ),
)


@dataclass(frozen=True)
class BundleLoadResult:
    """책 묶음 적재의 결과(docs/API.md 4.9절의 책 묶음의 성공 응답).

    ignored_fields와 normalized_embeddings는 검증이 돌려준 항목을 같은 순서로 담되, 파일 이름과 필드
    이름의 짝이 없는 서로게이트를 응답에 담을 수 있는 글자로 바꾼 값이다. 없으면 빈 튜플이다.
    """

    bundle_type: str  # "book"
    book_id: str
    version_no: int
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]


@dataclass(frozen=True)
class MusicLoadResult:
    """음악 묶음 적재의 결과(docs/API.md 4.9절의 음악 묶음의 성공 응답).

    - tracks는 이번에 새 버전을 만든 곡과 그 버전이며, 저장이 돌려준 순서(곡 ID의 오름차순)다.
    - track_count는 tracks의 길이이고, new_track_count는 그 가운데 처음 적재한 곡의 수다.
    - segment_count는 이번에 저장한 구간의 수, 곧 검증을 마친 곡들의 구간의 합이다.
    - ignored_fields와 normalized_embeddings는 책 묶음의 결과와 같은 방식으로 담는다.
    """

    bundle_type: str  # "music"
    track_count: int
    new_track_count: int
    segment_count: int
    tracks: tuple[SavedTrackVersion, ...]
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]


class BundleService:
    def __init__(
        self,
        *,
        reader: BundleReader,
        store: BookStore,
        book_schema_version_no: int,
        music_store: MusicStore,
        object_storage: ObjectStorage,
        music_schema_version_no: int,
    ) -> None:
        self._reader = reader
        self._store = store
        self._book_schema_version_no = book_schema_version_no
        self._music_store = music_store
        self._object_storage = object_storage
        self._music_schema_version_no = music_schema_version_no

    async def load(self, data: bytes) -> BundleLoadResult | MusicLoadResult:
        """올린 묶음 파일의 바이트를 읽고, 검증하고, 저장한다.

        결과는 책 묶음이면 BundleLoadResult이고 음악 묶음이면 MusicLoadResult다. 묶음이 규격에
        어긋나면 AppError(422, BUNDLE_INVALID)를 올린다. 저장소와 음원 저장소가 던진 예외는 그대로
        올라간다.
        """
        bundle = await asyncio.to_thread(self._reader.read, data)
        if not bundle.manifest_read:
            raise _rejected(read_errors=bundle.errors, validation_errors=(), bundle_name="묶음")
        if _is_music_bundle(bundle.manifest):
            return await self._load_music(bundle)

        registered_models = await self._store.list_embedding_models()
        validation = await asyncio.to_thread(
            validate_book_bundle,
            bundle,
            registered_models=registered_models,
            accepted_schema_version_no=self._book_schema_version_no,
        )
        if validation.stopped:
            raise _rejected(
                read_errors=(), validation_errors=validation.errors, bundle_name="책 묶음"
            )
        if validation.read_errors or validation.errors:
            raise _rejected(
                read_errors=validation.read_errors,
                validation_errors=validation.errors,
                bundle_name="책 묶음",
            )
        book = validation.book
        if book is None:
            # validate_book_bundle은 오류가 없으면 책을 돌려준다. 이 약속이 깨진 것은 묶음의 문제가
            # 아니므로 BUNDLE_INVALID로 응답하지 않는다.
            raise RuntimeError("검증이 오류 없이 끝났지만 저장할 책을 돌려주지 않았습니다.")

        version_no = await self._store.save_book_version(book)
        logger.info(
            "책 묶음 적재: 책 %s, 버전 %d, 장면 %d개, 무시한 필드 %d개, 정규화한 벡터 %d개",
            book.id,
            version_no,
            len(book.scenes),
            len(validation.ignored_fields),
            sum(item.count for item in validation.normalized_embeddings),
        )
        return BundleLoadResult(
            bundle_type=BOOK_BUNDLE_TYPE,
            book_id=book.id,
            version_no=version_no,
            ignored_fields=_displayable_ignored_fields(validation.ignored_fields),
            normalized_embeddings=_displayable_normalized_embeddings(
                validation.normalized_embeddings
            ),
        )

    async def _load_music(self, bundle: ReadBundle) -> MusicLoadResult:
        """manifest.json을 읽은 음악 묶음을 검증하고, 음원을 확인하고, 저장한다(모듈 머리의 3~6)."""
        # 곡 파일의 모든 줄을 훑으므로 큰 묶음에서는 이벤트 루프를 오래 막는다. 스레드에서 돌린다.
        referenced = await asyncio.to_thread(referenced_tracks, bundle)
        loaded_tracks = await self._music_store.find_loaded_tracks(
            track_ids=referenced.track_ids, storage_keys=referenced.storage_keys
        )
        registered_models = await self._music_store.list_embedding_models()
        validation = await asyncio.to_thread(
            validate_music_bundle,
            bundle,
            registered_models=registered_models,
            accepted_schema_version_no=self._music_schema_version_no,
            loaded_tracks=loaded_tracks,
        )
        if validation.stopped:
            raise _rejected(
                read_errors=(), validation_errors=validation.errors, bundle_name="음악 묶음"
            )
        if validation.read_errors or validation.errors:
            raise _rejected(
                read_errors=validation.read_errors,
                validation_errors=validation.errors,
                bundle_name="음악 묶음",
            )
        tracks = validation.tracks
        if tracks is None:
            # validate_music_bundle은 오류가 없으면 곡들을 돌려준다. 이 약속이 깨진 것은 묶음의
            # 문제가 아니므로 BUNDLE_INVALID로 응답하지 않고 음원 저장소에도 묻지 않는다.
            raise RuntimeError("검증이 오류 없이 끝났지만 저장할 곡을 돌려주지 않았습니다.")

        # 음원 저장소의 예외(ObjectStorageError)는 잡지 않는다(ADR-061).
        missing_keys = await asyncio.to_thread(
            self._object_storage.find_missing_keys, [track.storage_key for track in tracks]
        )
        missing_audio = _missing_audio_errors(validation, tracks, missing_keys)
        if missing_audio:
            raise _rejected(
                read_errors=(), validation_errors=missing_audio, bundle_name="음악 묶음"
            )

        saved = await self._music_store.save_track_versions(tracks)
        new_track_count = sum(1 for track in saved if track.is_new)
        segment_count = sum(len(track.segments) for track in tracks)
        logger.info(
            "음악 묶음 적재: 곡 %d개, 처음 적재한 곡 %d개, 구간 %d개, 무시한 필드 %d개, "
            "정규화한 벡터 %d개",
            len(saved),
            new_track_count,
            segment_count,
            len(validation.ignored_fields),
            sum(item.count for item in validation.normalized_embeddings),
        )
        return MusicLoadResult(
            bundle_type=MUSIC_BUNDLE_TYPE,
            track_count=len(saved),
            new_track_count=new_track_count,
            segment_count=segment_count,
            tracks=tuple(saved),
            ignored_fields=_displayable_ignored_fields(validation.ignored_fields),
            normalized_embeddings=_displayable_normalized_embeddings(
                validation.normalized_embeddings
            ),
        )


def _is_music_bundle(manifest: object) -> bool:
    """manifest.json이 객체이고 bundle_type이 "music"인가. 아니면 모두 책 묶음의 길로 간다."""
    if not isinstance(manifest, Mapping):
        return False
    return cast("Mapping[str, object]", manifest).get("bundle_type") == MUSIC_BUNDLE_TYPE


def _missing_audio_errors(
    validation: MusicValidation, tracks: Sequence[TrackToStore], missing_keys: Sequence[str]
) -> list[BundleError]:
    """음원이 저장소에 없는 곡마다, 곡 파일의 그 곡의 줄을 가리키는 오류 하나. 곡 파일의 줄 순서다.

    tracks는 검증을 마친 곡들이며 곡 파일의 줄 순서다(MusicValidation). reason에는 음원 파일의
    이름을 적는다. 그 이름은 검증이 형식(영소문자, 숫자, 밑줄, 하이픈, 마침표)을 확인한 값이다.
    """
    missing = set(missing_keys)
    return [
        BundleError(
            file=validation.tracks_file,
            line_no=validation.track_line_nos[track.id],
            reason=(
                f'audio_file("{track.storage_key.removeprefix(AUDIO_PREFIX)}")이 음원 저장소에 '
                "없습니다. 음원을 저장소에 먼저 올린 뒤 묶음을 올립니다."
            ),
        )
        for track in tracks
        if track.storage_key in missing
    ]


def _displayable_ignored_fields(items: Sequence[IgnoredField]) -> tuple[IgnoredField, ...]:
    return tuple(
        IgnoredField(file=_displayable(item.file), field=_displayable(item.field)) for item in items
    )


def _displayable_normalized_embeddings(
    items: Sequence[NormalizedEmbeddings],
) -> tuple[NormalizedEmbeddings, ...]:
    return tuple(
        NormalizedEmbeddings(file=_displayable(item.file), count=item.count) for item in items
    )


def _rejected(
    *,
    read_errors: Sequence[BundleError],
    validation_errors: Sequence[BundleError],
    bundle_name: str,
) -> AppError:
    """읽기의 오류를 먼저, 검증의 오류를 다음에 담은 BUNDLE_INVALID. 거부한 사실과 수를 남긴다.

    bundle_name은 로그에 적는 묶음의 종류다. 음원이 저장소에 없다는 오류는 검증의 오류로 센다.
    """
    errors = [*read_errors, *validation_errors]
    logger.info(
        "%s 거부: 오류 %d개 (읽기 %d개, 검증 %d개)",
        bundle_name,
        len(errors),
        len(read_errors),
        len(validation_errors),
    )
    return BUNDLE_INVALID.error(detail=[_detail_item(error) for error in errors])


def _detail_item(error: BundleError) -> dict[str, object]:
    """docs/API.md 4.9절의 오류 항목. line_no는 있을 때만 넣고 null을 넣지 않는다.

    모양을 바꾸면 BUNDLE_INVALID의 detail_items도 함께 고친다. OpenAPI 문서가 그것을 싣는다.
    """
    item: dict[str, object] = {
        "file": _displayable(error.file),
        "reason": _displayable(error.reason),
    }
    if error.line_no is not None:
        item["line_no"] = error.line_no
    return item


def _displayable(text: str) -> str:
    """응답에 담을 수 있는 글자. 짝이 없는 서로게이트만 \\ud800 같은 글자로 바꾸고 나머지는 둔다."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")
