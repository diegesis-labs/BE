"""포트의 자리 (docs/ARCHITECTURE.md 8절, ADR-029).

핵심 로직이 바깥 세계나 저장소에 기대하는 약속(Protocol)은 모두 app/core/ports.py에 둔다.
기능 폴더의 service가 저장소에 기대하는 AuthStore, BookStore, MusicStore도 여기에 있다. 포트가
여러 파일에 흩어지면 무엇이 갈아 끼울 수 있는 자리인지 한눈에 보이지 않기 때문이다.

포트는 특정 기술의 이름을 알지 못한다. 그래서 ports.py는 표준 라이브러리 가운데 선언에 쓰는
모듈만 import한다(묶음을 여는 zipfile, 벡터 파일을 읽는 pyarrow, 데이터베이스의 SQLAlchemy는
어댑터와 repository의 일이다).
"""

import ast
import dataclasses
import inspect
import itertools
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast, get_args, get_origin, get_type_hints
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.bundle import ZipBundleReader
from app.auth.repository import AuthRepository
from app.books.repository import BooksRepository, get_books_repository
from app.core.ports import (
    AuthStore,
    BookInspector,
    BookListEntry,
    BookOutline,
    BookReader,
    BookStore,
    BundleReader,
    CandidateToStore,
    ChapterBody,
    ChapterOutline,
    ChapterScenes,
    DesignatedCandidate,
    EmbeddingCandidate,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedChapterOutline,
    InspectedEmbeddingModel,
    InspectedScene,
    InspectedSegment,
    InspectedSegmentModel,
    InspectedTrack,
    InspectedTrackEntry,
    InspectedTrackPage,
    InspectedTrackVersion,
    InspectedTrackVersionEntry,
    InspectedVersion,
    InspectedVersionEntry,
    LoadedTrack,
    LoginLookup,
    MentionedTrack,
    MusicStore,
    ObjectStorage,
    ObjectStorageError,
    ReactionStateReader,
    ReactionStates,
    ReactionStore,
    ReactionTarget,
    ReactionTargetReader,
    ReactionType,
    ReadingPosition,
    ReadingProgressStore,
    RecommendationStore,
    SavedTrackVersion,
    SceneReader,
    SceneSpan,
    SegmentMatch,
    SegmentToStore,
    SignedUrl,
    SpotifyAccessToken,
    SpotifyConnection,
    SpotifyConnectionStore,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    SpotifyProvider,
    SpotifyTokens,
    StreamingService,
    StreamingTrackRef,
    TokenCipher,
    TokenDecryptError,
    TrackInspector,
    TrackSort,
    TrackToStore,
    VectorSearch,
)
from app.music.repository import MusicRepository, get_music_repository
from app.playback.repository import PlaybackRepository, get_playback_repository
from app.recommendation.repository import (
    RecommendationRepository,
    get_recommendation_repository,
)
from app.spotify.repository import SpotifyRepository, get_spotify_repository
from tests.support.books import FakeBookInspector, FakeBookReader
from tests.support.music import FakeMusicStore, FakeObjectStorage, FakeTrackInspector
from tests.support.playback import (
    FakeReactionStateReader,
    FakeReactionStore,
    FakeReactionTargetReader,
)
from tests.support.reading_progress import FakeReadingProgressStore
from tests.support.recommendation import (
    FakeRecommendationStore,
    FakeSceneReader,
    FakeVectorSearch,
)
from tests.support.spotify import (
    FakeSpotifyConnectionStore,
    FakeSpotifyProvider,
    FakeTokenCipher,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "app"
PORTS_PATH = APP_DIR / "core" / "ports.py"


def protocol_classes(source: str) -> list[str]:
    """Protocol을 상속하는 클래스의 이름. `Protocol`, `typing.Protocol`, `Protocol[T]`를 센다."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef):
            continue
        for base in node.bases:
            target = base.value if isinstance(base, ast.Subscript) else base
            if (isinstance(target, ast.Name) and target.id == "Protocol") or (
                isinstance(target, ast.Attribute) and target.attr == "Protocol"
            ):
                found.append(node.name)
                break
    return found


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("class A(Protocol):\n    pass", ["A"]),
        ("class A(typing.Protocol):\n    pass", ["A"]),
        ("class A(Protocol[T]):\n    pass", ["A"]),
        ("class A(Base, Protocol):\n    pass", ["A"]),
        ("def f():\n    class A(Protocol):\n        pass\n    return A", ["A"]),
        ("class A(Base):\n    pass", []),
        ("class Protocolish(Base):\n    pass", []),
    ],
)
def test_protocol_class_detector(source: str, expected: list[str]) -> None:
    # 아래 검사가 Protocol을 놓치면 포트를 다른 파일에 선언해도 초록이 된다.
    assert protocol_classes(source) == expected


def test_ports_module_declares_store_ports() -> None:
    # 전제: 검출기가 ports.py의 포트를 실제로 찾는다.
    assert {
        "AuthStore",
        "LoginLookup",
        "IdentityProvider",
        "BundleReader",
        "BookStore",
        "BookReader",
        "BookInspector",
        "MusicStore",
        "ObjectStorage",
        "TrackInspector",
        "ReadingProgressStore",
        "SceneReader",
        "VectorSearch",
        "RecommendationStore",
        "ReactionTargetReader",
        "ReactionStore",
        "ReactionStateReader",
        "SpotifyProvider",
        "TokenCipher",
        "SpotifyConnectionStore",
    } <= set(protocol_classes(PORTS_PATH.read_text(encoding="utf-8")))


def imported_top_modules(source: str) -> set[str]:
    """소스가 import하는 모듈의 맨 앞 이름. 함수 안의 import도 센다. 상대 import는 "."으로 센다."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add("." if node.level else (node.module or "").split(".")[0])
    return found


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import zipfile", {"zipfile"}),
        ("import pyarrow.parquet as pq", {"pyarrow"}),
        ("from sqlalchemy.ext.asyncio import AsyncSession", {"sqlalchemy"}),
        ("def f():\n    import pyarrow\n    return pyarrow", {"pyarrow"}),
        ("from ..books import repository", {"."}),
        ("from collections.abc import Mapping\nimport uuid", {"collections", "uuid"}),
    ],
)
def test_imported_top_modules_detector(source: str, expected: set[str]) -> None:
    # 아래 검사가 import를 놓치면 ports.py가 기술을 import해도 초록이 된다.
    assert imported_top_modules(source) == expected


# ports.py가 import해도 되는 모듈. 선언에 쓰는 표준 라이브러리만 둔다. 포트에 새 타입이 필요해서
# 표준 라이브러리의 모듈을 더할 때에는 그것이 특정 기술의 이름이 아닌지 보고 여기에 더한다.
PORTS_ALLOWED_IMPORTS = {"collections", "dataclasses", "datetime", "typing", "uuid"}


def test_ports_module_imports_only_declaration_modules() -> None:
    imported = imported_top_modules(PORTS_PATH.read_text(encoding="utf-8"))

    assert imported - PORTS_ALLOWED_IMPORTS == set()


def test_protocols_are_declared_only_in_ports_module() -> None:
    elsewhere = {
        str(path.relative_to(REPO_ROOT)): names
        for path in sorted(APP_DIR.rglob("*.py"))
        if path != PORTS_PATH and (names := protocol_classes(path.read_text(encoding="utf-8")))
    }
    assert elsewhere == {}


def test_auth_repository_satisfies_both_store_ports() -> None:
    """AuthRepository는 service의 AuthStore와 관문의 LoginLookup을 함께 만족한다.

    두 대입은 pyright가 구조적으로 확인한다. 메서드의 이름이나 시그니처가 어긋나면 검사가 실패한다.
    """
    repository = AuthRepository(cast(AsyncSession, object()))
    store: AuthStore = repository
    lookup: LoginLookup = repository

    assert store is lookup


def test_books_repository_satisfies_book_store_port() -> None:
    """BooksRepository는 묶음 적재 service의 BookStore를 만족하고, 의존성 함수가 그것을 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름이나 시그니처가 어긋나면 검사가 실패한다.
    """
    session = cast(AsyncSession, object())
    store: BookStore = BooksRepository(session)
    from_dependency: BookStore = get_books_repository(session)

    assert isinstance(store, BooksRepository)
    assert isinstance(from_dependency, BooksRepository)


def test_zip_bundle_reader_satisfies_bundle_reader_port() -> None:
    """ZipBundleReader는 묶음 적재 service의 BundleReader를 만족한다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름이나 시그니처가 어긋나면 검사가 실패한다.
    """
    reader: BundleReader = ZipBundleReader(max_uncompressed_bytes=1)

    assert isinstance(reader, ZipBundleReader)


# --- BookReader (ADR-056) -------------------------------------------------------------


def public_methods(protocol: type) -> dict[str, list[str]]:
    """Protocol 클래스가 선언한 공개 메서드와 그 매개변수의 이름(self 포함)."""
    return {
        name: list(inspect.signature(value).parameters)
        for name, value in vars(protocol).items()
        if not name.startswith("_") and inspect.isfunction(value)
    }


def test_public_methods_detector() -> None:
    # 아래 검사가 메서드를 놓치면 BookReader에 장면이나 버전을 읽는 메서드를 더해도 초록이 된다.
    class Sample:
        async def read(self, book_id: str) -> None: ...

        def pick(self, book_id: str, version_no: int) -> None: ...

        def _helper(self) -> None: ...

    assert public_methods(Sample) == {
        "read": ["self", "book_id"],
        "pick": ["self", "book_id", "version_no"],
    }


def test_book_reader_has_only_the_three_reader_methods() -> None:
    """독자용 읽기 포트에는 장면과 버전을 고르는 기능이 없다(ADR-005, ADR-013, ADR-056).

    메서드는 책 목록, 책 한 권, 최신 버전의 챕터 하나뿐이며, version_no를 받는 메서드가 없다.
    """
    assert public_methods(BookReader) == {
        "list_books": ["self"],
        "get_book": ["self", "book_id"],
        "get_chapter": ["self", "book_id", "chapter_no"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(BookReader, name))
        for name in ("list_books", "get_book", "get_chapter")
    )


# 독자용 레코드의 필드. 장면의 범위, 캡션, 평가 라벨, 언급된 곡, 벡터, 읽은 위치(E6)를 담지 않는다.
@pytest.mark.parametrize(
    ("record", "field_names"),
    [
        (
            BookListEntry(id="b", title="t", author=None, language="ko", chapter_count=1),
            ["id", "title", "author", "language", "chapter_count"],
        ),
        (
            ChapterOutline(chapter_no=1, title="t", first_sentence_idx=0, last_sentence_idx=0),
            ["chapter_no", "title", "first_sentence_idx", "last_sentence_idx"],
        ),
        (
            BookOutline(id="b", title="t", author=None, language="ko", version_no=1, chapters=()),
            ["id", "title", "author", "language", "version_no", "chapters"],
        ),
        (
            ChapterBody(book_id="b", version_no=1, chapter_no=1, title="t", paragraphs=[]),
            ["book_id", "version_no", "chapter_no", "title", "paragraphs"],
        ),
    ],
)
def test_book_reader_records_are_frozen_and_carry_only_reader_fields(
    record: Any, field_names: list[str]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == field_names
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, field_names[0], "changed")


def test_books_repository_satisfies_book_reader_port() -> None:
    """BooksRepository는 독자용 조회 service의 BookReader를 만족하고, 의존성 함수가 그것을 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 세 메서드가 코루틴 함수인지 본다.
    """
    session = cast(AsyncSession, object())
    reader: BookReader = BooksRepository(session)
    from_dependency: BookReader = get_books_repository(session)

    assert isinstance(reader, BooksRepository)
    assert isinstance(from_dependency, BooksRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(BooksRepository, name))
        for name in public_methods(BookReader)
    )


def test_fake_book_reader_satisfies_book_reader_port() -> None:
    """FakeBookReader(tests/support/books.py)는 BookReader를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    """
    reader: BookReader = FakeBookReader()

    assert isinstance(reader, FakeBookReader)


# --- BookInspector (ADR-053, ADR-056) -------------------------------------------------


def test_book_inspector_has_the_four_inspector_methods() -> None:
    """관리자용 읽기 포트는 책 목록, 책과 버전 목록, 버전 요약, 버전의 챕터 넷을 가진다.

    네 메서드는 모두 코루틴 함수다. 버전과 챕터는 번호로 고른다.
    """
    assert public_methods(BookInspector) == {
        "inspect_books": ["self"],
        "inspect_book": ["self", "book_id"],
        "inspect_version": ["self", "book_id", "version_no"],
        "inspect_chapter": ["self", "book_id", "version_no", "chapter_no"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(BookInspector, name))
        for name in public_methods(BookInspector)
    )


def test_book_inspector_method_names_differ_from_book_reader() -> None:
    # BooksRepository 하나가 두 포트를 함께 만족하므로 이름이 겹치면 안 된다(ADR-056).
    assert set(public_methods(BookInspector)).isdisjoint(public_methods(BookReader))


_AT = datetime(2026, 12, 1, 5, 12, 33, tzinfo=UTC)

# 관리자용 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다. 벡터의 값을 담는
# 필드(Sequence[float] 등)와 데이터베이스의 장면 UUID를 담는 필드가 없다(ADR-053). 없는 저자,
# 평가 라벨, 아티스트는 None이 될 수 있다(ADR-041, ADR-042).
_INSPECTOR_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        InspectedBookEntry(
            id="b",
            title="t",
            author=None,
            language="ko",
            current_version_no=1,
            version_count=1,
            created_at=_AT,
            updated_at=_AT,
        ),
        {
            "id": str,
            "title": str,
            "author": str | None,
            "language": str,
            "current_version_no": int,
            "version_count": int,
            "created_at": datetime,
            "updated_at": datetime,
        },
    ),
    (
        InspectedVersionEntry(version_no=1, is_current=True, created_at=_AT),
        {"version_no": int, "is_current": bool, "created_at": datetime},
    ),
    (
        InspectedBook(
            id="b",
            title="t",
            author=None,
            language="ko",
            created_at=_AT,
            updated_at=_AT,
            versions=(),
        ),
        {
            "id": str,
            "title": str,
            "author": str | None,
            "language": str,
            "created_at": datetime,
            "updated_at": datetime,
            "versions": tuple[InspectedVersionEntry, ...],
        },
    ),
    (
        InspectedChapterOutline(
            chapter_no=1, title="t", first_sentence_idx=0, last_sentence_idx=0, scene_count=0
        ),
        {
            "chapter_no": int,
            "title": str,
            "first_sentence_idx": int,
            "last_sentence_idx": int,
            "scene_count": int,
        },
    ),
    (
        InspectedEmbeddingModel(name="muq-mulan", dim=512, scene_count=0),
        {"name": str, "dim": int, "scene_count": int},
    ),
    (
        InspectedVersion(
            book_id="b",
            version_no=1,
            is_current=True,
            created_at=_AT,
            chapter_count=0,
            sentence_count=0,
            scene_count=0,
            chapters=(),
            embedding_models=(),
        ),
        {
            "book_id": str,
            "version_no": int,
            "is_current": bool,
            "created_at": datetime,
            "chapter_count": int,
            "sentence_count": int,
            "scene_count": int,
            "chapters": tuple[InspectedChapterOutline, ...],
            "embedding_models": tuple[InspectedEmbeddingModel, ...],
        },
    ),
    (
        InspectedScene(
            external_id="s1",
            start_sentence_idx=0,
            end_sentence_idx=0,
            caption="c",
            valence=None,
            arousal=None,
            tags=None,
            gems=None,
            mentioned_tracks=(),
            embedding_models=(),
        ),
        {
            "external_id": str,
            "start_sentence_idx": int,
            "end_sentence_idx": int,
            "caption": str,
            "valence": float | None,
            "arousal": float | None,
            "tags": tuple[str, ...] | None,
            "gems": tuple[str, ...] | None,
            "mentioned_tracks": tuple[MentionedTrack, ...],
            "embedding_models": tuple[str, ...],
        },
    ),
    (
        InspectedChapter(
            book_id="b",
            version_no=1,
            chapter_no=1,
            title="t",
            first_sentence_idx=0,
            last_sentence_idx=0,
            paragraphs=[],
            scenes=(),
        ),
        {
            "book_id": str,
            "version_no": int,
            "chapter_no": int,
            "title": str,
            "first_sentence_idx": int,
            "last_sentence_idx": int,
            "paragraphs": Sequence[Mapping[str, object]],
            "scenes": tuple[InspectedScene, ...],
        },
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _INSPECTOR_RECORDS,
    ids=[type(record).__name__ for record, _ in _INSPECTOR_RECORDS],
)
def test_book_inspector_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, next(iter(field_types)), "changed")


def test_inspector_records_cover_every_inspected_record_in_ports() -> None:
    # 책(위 표)과 곡(아래 _TRACK_INSPECTOR_RECORDS)의 표에 빠진 Inspected 레코드가 있으면, 그
    # 레코드에 벡터의 값이나 데이터베이스의 UUID를 담는 필드를 더해도 초록이 된다.
    declared = {
        node.name
        for node in ast.walk(ast.parse(PORTS_PATH.read_text(encoding="utf-8")))
        if isinstance(node, ast.ClassDef) and node.name.startswith("Inspected")
    }
    tabled = [type(record).__name__ for record, _ in _INSPECTOR_RECORDS + _TRACK_INSPECTOR_RECORDS]

    assert declared == set(tabled)
    assert len(tabled) == len(set(tabled))


def test_books_repository_satisfies_book_inspector_port() -> None:
    """BooksRepository는 관리자용 조회 service의 BookInspector를 만족하고, 의존성 함수가 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 네 메서드가 코루틴 함수인지 본다. 같은 repository가 BookReader도 만족한다.
    """
    session = cast(AsyncSession, object())
    repository = BooksRepository(session)
    inspector: BookInspector = repository
    reader: BookReader = repository
    from_dependency: BookInspector = get_books_repository(session)

    assert inspector is reader
    assert isinstance(from_dependency, BooksRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(BooksRepository, name))
        for name in public_methods(BookInspector)
    )


def test_fake_book_inspector_satisfies_book_inspector_port() -> None:
    """FakeBookInspector(tests/support/books.py)는 BookInspector를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 네 메서드가 코루틴 함수인지 본다.
    """
    inspector: BookInspector = FakeBookInspector()

    assert isinstance(inspector, FakeBookInspector)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeBookInspector, name))
        for name in public_methods(BookInspector)
    )


# --- MusicStore (ADR-060, ADR-066) ----------------------------------------------------


def test_music_store_has_the_three_store_methods() -> None:
    """음악 저장 포트는 등록된 모델, 이미 적재된 곡, 곡들의 저장 셋을 가진다(E5 T5.1.2).

    세 메서드는 모두 코루틴 함수다. 이미 적재된 곡을 찾는 기능은 ID와 음원 키의 목록을 이름으로
    받는다.
    """
    assert public_methods(MusicStore) == {
        "list_embedding_models": ["self"],
        "find_loaded_tracks": ["self", "track_ids", "storage_keys"],
        "save_track_versions": ["self", "tracks"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(MusicStore, name))
        for name in public_methods(MusicStore)
    )
    find_parameters = inspect.signature(MusicStore.find_loaded_tracks).parameters
    assert all(
        find_parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("track_ids", "storage_keys")
    )


# --- ObjectStorage (ADR-062, ADR-064, ADR-065) ----------------------------------------


def test_object_storage_has_only_the_two_sync_read_methods() -> None:
    """음원 저장소 포트는 서명된 주소의 발급과 없는 키의 확인 둘만 가진다(E5 T5.2.1).

    두 메서드는 동기 함수다. 객체를 올리거나 지우는 기능이 없다. 백엔드는 버킷에 쓰지 않는다
    (ADR-062, ADR-064).
    """
    assert public_methods(ObjectStorage) == {
        "sign_get_url": ["self", "key"],
        "find_missing_keys": ["self", "keys"],
    }
    assert not any(
        inspect.iscoroutinefunction(getattr(ObjectStorage, name))
        for name in public_methods(ObjectStorage)
    )


def test_object_storage_error_is_an_exception_of_its_own() -> None:
    # 저장소를 쓸 수 없다는 것을 다른 예외(검증 오류 등)와 가려 잡을 수 있어야 한다(ADR-061).
    assert issubclass(ObjectStorageError, Exception)
    assert ObjectStorageError is not Exception


# 음악 저장과 음원 저장소의 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다.
# 평가 라벨 네 값은 묶음에 없으면 None이다(ADR-041).
_MUSIC_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        SegmentToStore(
            external_id="a1",
            start_ms=0,
            end_ms=1,
            valence=None,
            arousal=None,
            tags=None,
            gems=None,
            embeddings={},
        ),
        {
            "external_id": str,
            "start_ms": int,
            "end_ms": int,
            "valence": float | None,
            "arousal": float | None,
            "tags": tuple[str, ...] | None,
            "gems": tuple[str, ...] | None,
            "embeddings": Mapping[str, Sequence[float]],
        },
    ),
    (
        TrackToStore(
            id="track_a",
            title="t",
            artist="a",
            duration_ms=1,
            license="CC-BY-4.0",
            attribution="a",
            storage_key="audio/track_a.mp3",
            segments=(),
        ),
        {
            "id": str,
            "title": str,
            "artist": str,
            "duration_ms": int,
            "license": str,
            "attribution": str,
            "storage_key": str,
            "segments": tuple[SegmentToStore, ...],
        },
    ),
    (
        LoadedTrack(id="track_a", storage_key="audio/track_a.mp3"),
        {"id": str, "storage_key": str},
    ),
    (
        SavedTrackVersion(id="track_a", version_no=1, is_new=True),
        {"id": str, "version_no": int, "is_new": bool},
    ),
    (
        SignedUrl(url="https://example.com/audio/track_a.mp3", expires_at=_AT),
        {"url": str, "expires_at": datetime},
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _MUSIC_RECORDS,
    ids=[type(record).__name__ for record, _ in _MUSIC_RECORDS],
)
def test_music_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, next(iter(field_types)), "changed")


def test_music_repository_satisfies_music_store_port() -> None:
    """MusicRepository는 묶음 적재 service의 MusicStore를 만족하고, 의존성 함수가 그것을 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름이나 시그니처가 어긋나면 검사가 실패한다.
    실행에서는 세 메서드가 코루틴 함수인지 본다(ADR-033, ADR-066).
    """
    session = cast(AsyncSession, object())
    store: MusicStore = MusicRepository(session)
    from_dependency: MusicStore = get_music_repository(session)

    assert isinstance(store, MusicRepository)
    assert isinstance(from_dependency, MusicRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(MusicRepository, name))
        for name in public_methods(MusicStore)
    )


def test_fake_music_store_satisfies_music_store_port() -> None:
    """FakeMusicStore(tests/support/music.py)는 MusicStore를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 세 메서드가 코루틴 함수인지 본다.
    """
    store: MusicStore = FakeMusicStore()

    assert isinstance(store, FakeMusicStore)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeMusicStore, name))
        for name in public_methods(MusicStore)
    )


def test_fake_object_storage_satisfies_object_storage_port() -> None:
    """FakeObjectStorage(tests/support/music.py)는 ObjectStorage를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 두 메서드가 코루틴 함수가 아닌지 본다.
    """
    storage: ObjectStorage = FakeObjectStorage()

    assert isinstance(storage, FakeObjectStorage)
    assert not any(
        inspect.iscoroutinefunction(getattr(FakeObjectStorage, name))
        for name in public_methods(ObjectStorage)
    )


# --- TrackInspector (ADR-063, ADR-066) ------------------------------------------------


def test_track_inspector_has_the_three_inspector_methods() -> None:
    """관리자용 곡 읽기 포트는 곡의 목록, 곡과 버전 목록, 버전 하나 셋을 가진다(E5 T5.5.1).

    세 메서드는 모두 코루틴 함수다. 목록은 받을 수, 건너뛸 수, 순서, 찾을 말을 이름으로 받고, 버전은
    번호로 고른다.
    """
    assert public_methods(TrackInspector) == {
        "inspect_tracks": ["self", "limit", "offset", "sort", "query"],
        "inspect_track": ["self", "track_id"],
        "inspect_track_version": ["self", "track_id", "version_no"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(TrackInspector, name))
        for name in public_methods(TrackInspector)
    )
    list_parameters = inspect.signature(TrackInspector.inspect_tracks).parameters
    assert all(
        list_parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("limit", "offset", "sort", "query")
    )


def test_track_inspector_method_names_differ_from_music_store() -> None:
    # 음악 폴더의 저장소 하나가 두 포트를 함께 만족하므로 이름이 겹치면 안 된다(ADR-066).
    assert set(public_methods(TrackInspector)).isdisjoint(public_methods(MusicStore))


def test_track_sort_takes_only_id_and_recent() -> None:
    # 목록의 순서는 곡 ID의 순서와 마지막으로 적재한 순서 둘뿐이다(API.md 4.12절).
    assert get_origin(TrackSort) is Literal
    assert get_args(TrackSort) == ("id", "recent")
    hints = get_type_hints(TrackInspector.inspect_tracks)
    assert hints["sort"] == TrackSort
    assert hints["query"] == str | None
    assert (hints["limit"], hints["offset"]) == (int, int)


# 관리자용 곡 조회의 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다. 벡터의 값을
# 담는 필드(Sequence[float] 등)와 데이터베이스의 구간 UUID를 담는 필드가 없다(ADR-063). 없는 평가
# 라벨은 None이 될 수 있다(ADR-041).
_TRACK_INSPECTOR_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        InspectedTrackEntry(
            id="track_a",
            title="t",
            artist="a",
            duration_ms=1,
            license="CC-BY-4.0",
            is_excluded=False,
            current_version_no=1,
            version_count=1,
            segment_count=0,
            created_at=_AT,
            updated_at=_AT,
        ),
        {
            "id": str,
            "title": str,
            "artist": str,
            "duration_ms": int,
            "license": str,
            "is_excluded": bool,
            "current_version_no": int,
            "version_count": int,
            "segment_count": int,
            "created_at": datetime,
            "updated_at": datetime,
        },
    ),
    (
        InspectedTrackPage(total_count=0, tracks=()),
        {"total_count": int, "tracks": tuple[InspectedTrackEntry, ...]},
    ),
    (
        InspectedTrackVersionEntry(version_no=1, is_current=True, created_at=_AT, segment_count=0),
        {"version_no": int, "is_current": bool, "created_at": datetime, "segment_count": int},
    ),
    (
        InspectedTrack(
            id="track_a",
            title="t",
            artist="a",
            duration_ms=1,
            license="CC-BY-4.0",
            attribution="a",
            storage_key="audio/track_a.mp3",
            is_excluded=False,
            created_at=_AT,
            updated_at=_AT,
            versions=(),
        ),
        {
            "id": str,
            "title": str,
            "artist": str,
            "duration_ms": int,
            "license": str,
            "attribution": str,
            "storage_key": str,
            "is_excluded": bool,
            "created_at": datetime,
            "updated_at": datetime,
            "versions": tuple[InspectedTrackVersionEntry, ...],
        },
    ),
    (
        InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=0),
        {"name": str, "dim": int, "segment_count": int},
    ),
    (
        InspectedSegment(
            external_id="a1",
            start_ms=0,
            end_ms=1,
            valence=None,
            arousal=None,
            tags=None,
            gems=None,
            embedding_models=(),
        ),
        {
            "external_id": str,
            "start_ms": int,
            "end_ms": int,
            "valence": float | None,
            "arousal": float | None,
            "tags": tuple[str, ...] | None,
            "gems": tuple[str, ...] | None,
            "embedding_models": tuple[str, ...],
        },
    ),
    (
        InspectedTrackVersion(
            track_id="track_a",
            version_no=1,
            is_current=True,
            created_at=_AT,
            segment_count=0,
            embedding_models=(),
            segments=(),
        ),
        {
            "track_id": str,
            "version_no": int,
            "is_current": bool,
            "created_at": datetime,
            "segment_count": int,
            "embedding_models": tuple[InspectedSegmentModel, ...],
            "segments": tuple[InspectedSegment, ...],
        },
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _TRACK_INSPECTOR_RECORDS,
    ids=[type(record).__name__ for record, _ in _TRACK_INSPECTOR_RECORDS],
)
def test_track_inspector_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, next(iter(field_types)), "changed")


def test_music_repository_satisfies_track_inspector_port() -> None:
    """MusicRepository는 관리자용 곡 조회 service의 TrackInspector를 만족하고, 의존성 함수가 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 세 메서드가 코루틴 함수인지 본다. 같은 저장소가 MusicStore도 만족한다
    (ADR-066).
    """
    session = cast(AsyncSession, object())
    repository = MusicRepository(session)
    inspector: TrackInspector = repository
    store: MusicStore = repository
    from_dependency: TrackInspector = get_music_repository(session)

    assert inspector is store
    assert isinstance(from_dependency, MusicRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(MusicRepository, name))
        for name in public_methods(TrackInspector)
    )


def test_fake_track_inspector_satisfies_track_inspector_port() -> None:
    """FakeTrackInspector(tests/support/music.py)는 TrackInspector를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 세 메서드가 코루틴 함수인지 본다.
    """
    inspector: TrackInspector = FakeTrackInspector()

    assert isinstance(inspector, FakeTrackInspector)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeTrackInspector, name))
        for name in public_methods(TrackInspector)
    )


# --- 스트리밍 서비스 (ADR-075) ------------------------------------------------------------


def test_streaming_service_takes_only_spotify() -> None:
    # 이번에 붙이는 서비스는 Spotify 하나다. 쓰이지 않는 서비스의 이름을 미리 더하지 않는다.
    assert get_origin(StreamingService) is Literal
    assert get_args(StreamingService) == ("spotify",)


# 서비스와 곡 ID의 쌍, 그리고 쌍의 목록을 담는 언급된 곡. 필드의 이름과 순서, 타입을 통째로 견준다.
# refs는 등록표의 순서이며 바꿀 수 없는 튜플이다.
_STREAMING_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        StreamingTrackRef(service="spotify", track_id="t"),
        {"service": StreamingService, "track_id": str},
    ),
    (
        MentionedTrack(title="t", artist=None),
        {"title": str, "artist": str | None, "refs": tuple[StreamingTrackRef, ...]},
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _STREAMING_RECORDS,
    ids=[type(record).__name__ for record, _ in _STREAMING_RECORDS],
)
def test_streaming_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, next(iter(field_types)), "changed")


def test_mentioned_track_without_refs_has_an_empty_tuple() -> None:
    # 쌍을 넘기지 않고 제목과 아티스트만으로 만든 곡은 쌍이 없는 곡이다.
    assert MentionedTrack(title="t", artist=None).refs == ()


# --- 읽은 위치 (ADR-070, ADR-072) ---------------------------------------------------------


def test_reading_progress_store_has_the_save_and_get_methods() -> None:
    """읽은 위치의 포트는 저장과 읽기 둘만 가지며, 둘 다 코루틴 함수다(T6.2.2)."""
    assert public_methods(ReadingProgressStore) == {
        "save_position": ["self", "user_id", "book_id", "position"],
        "get_position": ["self", "user_id", "book_id"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(ReadingProgressStore, name))
        for name in ("save_position", "get_position")
    )


def test_reading_progress_store_method_names_differ_from_the_other_book_ports() -> None:
    # 책 저장소 하나가 BookStore, BookReader, BookInspector와 함께 이 포트를 만족하므로 이름이
    # 겹치면 안 된다.
    names = set(public_methods(ReadingProgressStore))
    for other in (BookStore, BookReader, BookInspector):
        assert names.isdisjoint(public_methods(other)), other.__name__


def test_reading_position_is_frozen_and_carries_the_chapter_and_first_sentence() -> None:
    position = ReadingPosition(chapter_no=1, first_sentence_idx=50)

    assert [field.name for field in dataclasses.fields(position)] == [
        "chapter_no",
        "first_sentence_idx",
    ]
    assert get_type_hints(ReadingPosition) == {"chapter_no": int, "first_sentence_idx": int}
    for name in ("chapter_no", "first_sentence_idx"):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(position, name, 2)


def test_fake_reading_progress_store_satisfies_reading_progress_store_port() -> None:
    """FakeReadingProgressStore(tests/support/reading_progress.py)는 포트를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    """
    store: ReadingProgressStore = FakeReadingProgressStore()

    assert isinstance(store, FakeReadingProgressStore)


def test_books_repository_satisfies_reading_progress_store_port() -> None:
    """BooksRepository는 독자용 service의 ReadingProgressStore를 만족하고, 의존성 함수가 만든다.

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 두 메서드가 코루틴 함수인지 본다. 같은 repository가 BookReader도 만족한다.
    """
    session = cast(AsyncSession, object())
    repository = BooksRepository(session)
    store: ReadingProgressStore = repository
    reader: BookReader = repository
    from_dependency: ReadingProgressStore = get_books_repository(session)

    assert store is reader
    assert isinstance(from_dependency, BooksRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(BooksRepository, name))
        for name in public_methods(ReadingProgressStore)
    )


# --- 위치 알림 (ADR-070, ADR-071, ADR-072, ADR-075) ---------------------------------------


def test_scene_reader_has_the_scene_and_vector_methods() -> None:
    """장면을 읽는 포트는 겹치는 장면과 장면의 벡터 둘을 가지며, 둘 다 코루틴 함수다(T6.3.2)."""
    assert public_methods(SceneReader) == {
        "find_scenes": [
            "self",
            "book_id",
            "chapter_no",
            "first_sentence_idx",
            "last_sentence_idx",
        ],
        "get_scene_vector": ["self", "scene_id", "embedding_model_id"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(SceneReader, name))
        for name in public_methods(SceneReader)
    )


def test_vector_search_has_only_the_search_method() -> None:
    """벡터 검색의 포트는 검색 하나만 가지며 코루틴 함수다(T6.3.3)."""
    assert public_methods(VectorSearch) == {
        "search_segments": ["self", "vector", "embedding_model_id", "k"],
    }
    assert inspect.iscoroutinefunction(VectorSearch.search_segments)


def test_recommendation_store_has_the_three_record_methods() -> None:
    """선곡 기록의 포트는 모델 찾기, 후보들의 저장, 기록의 장면 찾기 셋을 가진다(T6.4.2).

    셋 다 코루틴 함수다. 저장은 사용자, 장면, 모델, 후보를 이름으로만 받는다. 같은 타입(UUID)인
    사용자와 장면을 자리로 받으면 뒤바꿔 넘겨도 타입 검사가 잡지 못한다.
    """
    assert public_methods(RecommendationStore) == {
        "find_embedding_model_id": ["self", "name"],
        "save_candidates": ["self", "user_id", "scene_id", "embedding_model_id", "candidates"],
        "find_scene_id": ["self", "recommendation_id", "user_id"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(RecommendationStore, name))
        for name in public_methods(RecommendationStore)
    )
    save_parameters = inspect.signature(RecommendationStore.save_candidates).parameters
    assert all(
        save_parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("user_id", "scene_id", "embedding_model_id", "candidates")
    )


def test_position_port_methods_take_and_return_the_declared_types() -> None:
    # 인자와 반환의 타입을 통째로 견준다. 없는 대상은 예외가 아니라 None으로 알리고(ADR-054,
    # ADR-072), 저장은 선곡 ID를 받은 후보의 순서대로 돌려준다(ADR-071).
    assert get_type_hints(SceneReader.find_scenes) == {
        "book_id": str,
        "chapter_no": int,
        "first_sentence_idx": int,
        "last_sentence_idx": int,
        "return": ChapterScenes | None,
    }
    assert get_type_hints(SceneReader.get_scene_vector) == {
        "scene_id": UUID,
        "embedding_model_id": int,
        "return": Sequence[float] | None,
    }
    assert get_type_hints(VectorSearch.search_segments) == {
        "vector": Sequence[float],
        "embedding_model_id": int,
        "k": int,
        "return": list[SegmentMatch],
    }
    assert get_type_hints(RecommendationStore.find_embedding_model_id) == {
        "name": str,
        "return": int | None,
    }
    assert get_type_hints(RecommendationStore.save_candidates) == {
        "user_id": UUID,
        "scene_id": UUID,
        "embedding_model_id": int,
        "candidates": Sequence[CandidateToStore],
        "return": list[UUID],
    }
    assert get_type_hints(RecommendationStore.find_scene_id) == {
        "recommendation_id": UUID,
        "user_id": UUID,
        "return": UUID | None,
    }


def test_vector_search_and_scene_reader_take_no_user_and_there_is_no_pgvector_adapter() -> None:
    """TC-6.3.14: 벡터 검색은 음악 저장소가 구현하고, 장면과 구간의 포트는 사용자를 받지 않는다.

    좋아요와 싫어요는 후보를 고르는 데 쓰지 않으므로 검색은 사용자를 받지 않는다(D-75). 후보의
    표시는 ReactionStateReader가 따로 읽는다. 벡터 검색의 어댑터를 app/adapters/에 따로 두지
    않는다(ADR-070).
    """
    for port in (VectorSearch, SceneReader):
        for name, parameters in public_methods(port).items():
            assert not [p for p in parameters if "user" in p], f"{port.__name__}.{name}"

    adapters = APP_DIR / "adapters"
    assert adapters.is_dir()  # 전제: 아래 검사가 없는 폴더를 보고 초록이 되지 않는다.
    assert not (adapters / "pgvector.py").exists()
    assert [p.name for p in adapters.rglob("*.py") if "pgvector" in p.name.lower()] == []


def test_candidate_to_store_is_either_a_designated_or_an_embedding_candidate() -> None:
    # 저장할 후보는 지정 곡과 임베딩의 두 갈래뿐이다(ADR-071의 selection_reason).
    assert get_args(CandidateToStore) == (DesignatedCandidate, EmbeddingCandidate)


_SCENE_ID = UUID("00000000-0000-4000-8000-00000000000a")
_SEGMENT_ID = UUID("00000000-0000-4000-8000-00000000000b")

# 위치 알림의 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다. 지정 곡은 쌍만
# 알고 서비스의 이름이 붙은 필드를 갖지 않는다(ADR-075). 곡의 아티스트, 라이선스, 저작자 표기는
# tracks에서 NOT NULL인 열이라 None이 될 수 없다.
_POSITION_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        SceneSpan(id=_SCENE_ID, start_sentence_idx=10, end_sentence_idx=29, mentioned_tracks=()),
        {
            "id": UUID,
            "start_sentence_idx": int,
            "end_sentence_idx": int,
            "mentioned_tracks": tuple[MentionedTrack, ...],
        },
    ),
    (
        ChapterScenes(first_sentence_idx=0, last_sentence_idx=99, scenes=()),
        {
            "first_sentence_idx": int,
            "last_sentence_idx": int,
            "scenes": tuple[SceneSpan, ...],
        },
    ),
    (
        SegmentMatch(
            track_id="track_a",
            title="t",
            artist="a",
            duration_ms=1,
            license="CC-BY-4.0",
            attribution="a",
            audio_key="audio/track_a.mp3",
            segment_id=_SEGMENT_ID,
            start_ms=0,
            end_ms=1,
            similarity=1.0,
        ),
        {
            "track_id": str,
            "title": str,
            "artist": str,
            "duration_ms": int,
            "license": str,
            "attribution": str,
            "audio_key": str,
            "segment_id": UUID,
            "start_ms": int,
            "end_ms": int,
            "similarity": float,
        },
    ),
    (
        DesignatedCandidate(refs=(StreamingTrackRef(service="spotify", track_id="t"),)),
        {"refs": tuple[StreamingTrackRef, ...]},
    ),
    (
        EmbeddingCandidate(track_id="track_a", segment_id=_SEGMENT_ID, similarity=0.6),
        {"track_id": str, "segment_id": UUID, "similarity": float},
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _POSITION_RECORDS,
    ids=[type(record).__name__ for record, _ in _POSITION_RECORDS],
)
def test_position_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    for name in field_types:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, name, "changed")


def test_scene_reader_method_names_differ_from_the_other_book_ports() -> None:
    # 책 저장소 하나가 BookStore, BookReader, BookInspector, ReadingProgressStore와 함께 이 포트를
    # 만족하므로 이름이 겹치면 안 된다(ADR-070).
    names = set(public_methods(SceneReader))
    for other in (BookStore, BookReader, BookInspector, ReadingProgressStore):
        assert names.isdisjoint(public_methods(other)), other.__name__


def test_vector_search_method_names_differ_from_the_other_music_ports() -> None:
    # 음악 저장소 하나가 MusicStore, TrackInspector와 함께 이 포트를 만족하므로 이름이 겹치면 안
    # 된다(ADR-070).
    names = set(public_methods(VectorSearch))
    for other in (MusicStore, TrackInspector):
        assert names.isdisjoint(public_methods(other)), other.__name__


def test_books_repository_satisfies_scene_reader_port() -> None:
    """BooksRepository는 위치 알림 service의 SceneReader를 만족하고, 의존성 함수가 만든다(ADR-070).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 두 메서드가 코루틴 함수인지 본다. 같은 repository가 BookReader와
    BookInspector도 만족한다.
    """
    session = cast(AsyncSession, object())
    repository = BooksRepository(session)
    scenes: SceneReader = repository
    reader: BookReader = repository
    inspector: BookInspector = repository
    from_dependency: SceneReader = get_books_repository(session)

    assert scenes is reader is inspector
    assert isinstance(from_dependency, BooksRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(BooksRepository, name))
        for name in public_methods(SceneReader)
    )


def test_fake_scene_reader_satisfies_scene_reader_port() -> None:
    """TC-6.3.14: FakeSceneReader(tests/support/recommendation.py)는 SceneReader를 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 두 메서드가 코루틴 함수인지 본다.
    """
    reader: SceneReader = FakeSceneReader()

    assert isinstance(reader, FakeSceneReader)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeSceneReader, name))
        for name in public_methods(SceneReader)
    )


def test_music_repository_satisfies_vector_search_port() -> None:
    """MusicRepository는 위치 알림 service의 VectorSearch를 만족하고, 의존성 함수가 만든다(ADR-070).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 검색이 코루틴 함수인지 본다. 같은 repository가 MusicStore와
    TrackInspector도 만족한다.
    """
    session = cast(AsyncSession, object())
    repository = MusicRepository(session)
    search: VectorSearch = repository
    store: MusicStore = repository
    inspector: TrackInspector = repository
    from_dependency: VectorSearch = get_music_repository(session)

    assert search is store is inspector
    assert isinstance(from_dependency, MusicRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(MusicRepository, name))
        for name in public_methods(VectorSearch)
    )


def test_fake_vector_search_satisfies_vector_search_port() -> None:
    """TC-6.3.14: FakeVectorSearch(tests/support/recommendation.py)는 VectorSearch를 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 검색이 코루틴 함수인지 본다.
    """
    search: VectorSearch = FakeVectorSearch()

    assert isinstance(search, FakeVectorSearch)
    assert inspect.iscoroutinefunction(FakeVectorSearch.search_segments)


def test_fake_recommendation_store_satisfies_recommendation_store_port() -> None:
    """FakeRecommendationStore(tests/support/recommendation.py)는 RecommendationStore를 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자(이름으로만 받는 것 포함), 반환 타입이 포트와
    어긋나면 검사가 실패한다. 실행에서는 세 메서드가 코루틴 함수인지 본다.
    """
    store: RecommendationStore = FakeRecommendationStore()

    assert isinstance(store, FakeRecommendationStore)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeRecommendationStore, name))
        for name in public_methods(RecommendationStore)
    )


def test_recommendation_repository_satisfies_recommendation_store_port() -> None:
    """RecommendationRepository는 위치 알림 service의 RecommendationStore를 만족하고, 의존성 함수가
    그것을 만든다(ADR-033, ADR-070).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자(이름으로만 받는 것 포함), 반환 타입이
    포트와 어긋나면 검사가 실패한다. 실행에서는 세 메서드가 코루틴 함수인지 본다.
    """
    session = cast(AsyncSession, object())
    repository = RecommendationRepository(session)
    store: RecommendationStore = repository
    from_dependency: RecommendationStore = get_recommendation_repository(session)

    assert store is repository
    assert isinstance(from_dependency, RecommendationRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(RecommendationRepository, name))
        for name in public_methods(RecommendationStore)
    )


# --- 반응 기록 (ADR-077, ADR-078) ------------------------------------------------------


def test_reaction_type_is_exactly_the_six_reactions() -> None:
    """TC-7.2.8: 반응의 종류는 API.md 4.8절의 여섯 값이며, 그 순서다.

    요청 형식과 playback_events.type의 CHECK가 같은 값을 쓴다. 일시정지는 반응이 아니다(D-46).
    """
    assert get_origin(ReactionType) is Literal
    assert get_args(ReactionType) == (
        "started",
        "completed",
        "liked",
        "unliked",
        "disliked",
        "undisliked",
    )


def test_reaction_target_reader_has_only_the_find_method() -> None:
    """대상을 찾는 포트는 선곡 ID와 사용자로 찾는 기능 하나만 가지며 코루틴 함수다(T7.2.1)."""
    assert public_methods(ReactionTargetReader) == {
        "find_reaction_target": ["self", "recommendation_id", "user_id"],
    }
    assert inspect.iscoroutinefunction(ReactionTargetReader.find_reaction_target)


def test_reaction_store_has_the_event_method_and_the_four_state_methods() -> None:
    """반응과 상태를 쓰는 포트는 반응 더하기와 좋아요, 싫어요의 넣기와 지우기를 가진다(T7.2.1).

    다섯 모두 코루틴 함수다. 상태의 기능은 사용자와 대상만 받는다. 장면이나 뽑힌 이유를 받지 않는다
    (D-74).
    """
    assert public_methods(ReactionStore) == {
        "add_event": ["self", "recommendation_id", "reaction_type", "position_ms"],
        "add_like": ["self", "user_id", "target"],
        "remove_like": ["self", "user_id", "target"],
        "add_dislike": ["self", "user_id", "target"],
        "remove_dislike": ["self", "user_id", "target"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(ReactionStore, name))
        for name in public_methods(ReactionStore)
    )


def test_reaction_state_reader_takes_the_values_by_name_and_no_scene() -> None:
    """상태를 읽는 포트는 사용자와 곡, 구간, 쌍을 받는 기능 하나만 가진다(T7.2.1, D-74).

    코루틴 함수다. 곡, 구간, 쌍은 이름으로만 받는다. 셋 다 목록이라 자리로 받으면 뒤바꿔 넘겨도
    눈에 띄지 않는다. 상태는 장면과 관계없으므로 장면을 받지 않는다.
    """
    assert public_methods(ReactionStateReader) == {
        "find_reaction_states": ["self", "user_id", "track_ids", "segment_ids", "refs"],
    }
    assert inspect.iscoroutinefunction(ReactionStateReader.find_reaction_states)
    parameters = inspect.signature(ReactionStateReader.find_reaction_states).parameters
    assert parameters["user_id"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert all(
        parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("track_ids", "segment_ids", "refs")
    )


def test_reaction_port_methods_take_and_return_the_declared_types() -> None:
    # 인자와 반환의 타입을 통째로 견준다. 없는 대상은 예외가 아니라 None으로 알리고(ADR-077),
    # 쌍은 StreamingTrackRef로만 다룬다(ADR-075).
    assert get_type_hints(ReactionTargetReader.find_reaction_target) == {
        "recommendation_id": UUID,
        "user_id": UUID,
        "return": ReactionTarget | None,
    }
    assert get_type_hints(ReactionStore.add_event) == {
        "recommendation_id": UUID,
        "reaction_type": ReactionType,
        "position_ms": int,
        "return": type(None),
    }
    for name in ("add_like", "remove_like", "add_dislike", "remove_dislike"):
        assert get_type_hints(getattr(ReactionStore, name)) == {
            "user_id": UUID,
            "target": ReactionTarget,
            "return": type(None),
        }, name
    assert get_type_hints(ReactionStateReader.find_reaction_states) == {
        "user_id": UUID,
        "track_ids": Sequence[str],
        "segment_ids": Sequence[UUID],
        "refs": Sequence[StreamingTrackRef],
        "return": ReactionStates,
    }


# 반응 기록의 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다. 대상과 상태는 쌍만
# 알고 서비스의 이름이 붙은 필드를 갖지 않으며(ADR-075), 장면과 뽑힌 이유를 갖지 않는다(D-74).
_REACTION_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        ReactionTarget(track_id="track_a", segment_id=_SEGMENT_ID, refs=()),
        {
            "track_id": str | None,
            "segment_id": UUID | None,
            "refs": tuple[StreamingTrackRef, ...],
        },
    ),
    (
        ReactionStates(),
        {
            "liked_track_ids": frozenset[str],
            "liked_refs": frozenset[StreamingTrackRef],
            "disliked_segment_ids": frozenset[UUID],
            "disliked_refs": frozenset[StreamingTrackRef],
        },
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _REACTION_RECORDS,
    ids=[type(record).__name__ for record, _ in _REACTION_RECORDS],
)
def test_reaction_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    for name in field_types:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, name, "changed")


def test_reaction_states_default_to_empty_frozensets() -> None:
    states = ReactionStates()

    for field in dataclasses.fields(states):
        value = getattr(states, field.name)
        assert isinstance(value, frozenset), field.name
        assert value == frozenset(), field.name


def test_reaction_target_reader_method_names_differ_from_recommendation_store() -> None:
    # 선곡 기록의 저장소 하나가 RecommendationStore와 함께 이 포트를 만족하므로 이름이 겹치면 안
    # 된다(ADR-078).
    assert set(public_methods(ReactionTargetReader)).isdisjoint(public_methods(RecommendationStore))


def test_reaction_store_method_names_differ_from_reaction_state_reader() -> None:
    # 반응 기록의 저장소 하나가 두 포트를 함께 만족하므로 이름이 겹치면 안 된다(ADR-078).
    assert set(public_methods(ReactionStore)).isdisjoint(public_methods(ReactionStateReader))


_REACTION_WORDS = ("reaction", "like", "dislike")


def names_about_reactions(protocol: type) -> list[str]:
    """Protocol의 공개 메서드와 그 매개변수의 이름 가운데 반응, 좋아요, 싫어요를 가리키는 것."""
    return [
        name
        for method, parameters in public_methods(protocol).items()
        for name in (method, *parameters)
        if any(word in name.lower() for word in _REACTION_WORDS)
    ]


def test_names_about_reactions_detector() -> None:
    # 아래 검사가 이름을 놓치면 앞 Epic의 포트에 반응의 기능이나 인자를 더해도 초록이 된다.
    class Sample:
        async def search(self, vector: list[float], disliked_segment_ids: list[str]) -> None: ...

        async def save_reaction(self, user_id: str) -> None: ...

        async def find(self, liked: bool, name: str) -> None: ...

        async def plain(self, scene_id: str) -> None: ...

    assert names_about_reactions(Sample) == ["disliked_segment_ids", "save_reaction", "liked"]


def test_position_ports_take_no_reactions() -> None:
    """TC-7.2.8: 앞 Epic의 위치 알림 포트에는 반응, 좋아요, 싫어요의 기능도 인자도 없다.

    좋아요와 싫어요는 후보를 고르는 데 쓰지 않는다(D-75). 그래서 장면 읽기, 벡터 검색, 선곡 기록의
    포트는 상태를 받지도 쓰지도 않는다. 후보의 표시는 ReactionStateReader가, 반응의 대상은
    ReactionTargetReader가 따로 맡는다(ADR-078). RecommendationStore의 기능이 앞 Epic의 셋
    그대로인지와 VectorSearch가 사용자를 받지 않는지는 위의 테스트가 본다.
    """
    for port in (SceneReader, VectorSearch, RecommendationStore):
        assert names_about_reactions(port) == [], port.__name__


def parameter_kinds(function: Any) -> list[tuple[str, object]]:
    """함수의 매개변수마다 (이름, 받는 방식). 받는 방식은 자리로, 이름으로만 같은 구별이다."""
    return [(p.name, p.kind) for p in inspect.signature(function).parameters.values()]


def test_parameter_kinds_detector() -> None:
    # 아래 검사가 받는 방식을 놓치면, 이름으로만 받아야 할 인자를 자리로도 받는 가짜가 초록이 된다.
    # 포트보다 넓게 받는 가짜는 pyright가 구조적으로 맞다고 보기 때문이다.
    class Sample:
        def strict(self, user_id: str, *, track_ids: list[str]) -> None: ...

        def loose(self, user_id: str, track_ids: list[str]) -> None: ...

    assert parameter_kinds(Sample.strict) == [
        ("self", inspect.Parameter.POSITIONAL_OR_KEYWORD),
        ("user_id", inspect.Parameter.POSITIONAL_OR_KEYWORD),
        ("track_ids", inspect.Parameter.KEYWORD_ONLY),
    ]
    assert parameter_kinds(Sample.strict) != parameter_kinds(Sample.loose)


def test_fake_reaction_target_reader_satisfies_reaction_target_reader_port() -> None:
    """TC-7.2.8: FakeReactionTargetReader(tests/support/playback.py)는 포트를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 기능이 코루틴 함수인지와, 매개변수의 이름과 받는 방식이 포트와 같은지 본다.
    """
    reader: ReactionTargetReader = FakeReactionTargetReader()

    assert isinstance(reader, FakeReactionTargetReader)
    assert inspect.iscoroutinefunction(FakeReactionTargetReader.find_reaction_target)
    assert parameter_kinds(FakeReactionTargetReader.find_reaction_target) == parameter_kinds(
        ReactionTargetReader.find_reaction_target
    )


def test_recommendation_repository_satisfies_reaction_target_reader_port() -> None:
    """TC-7.2.8: RecommendationRepository는 RecommendationStore와 함께 반응 기록 service의
    ReactionTargetReader를 만족하고, 의존성 함수가 그것을 만든다(ADR-033, ADR-078).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가
    실패한다. 실행에서는 기능이 코루틴 함수인지와, 매개변수의 이름과 받는 방식이 포트와 같은지 본다.
    """
    session = cast(AsyncSession, object())
    repository = RecommendationRepository(session)
    reader: ReactionTargetReader = repository
    from_dependency: ReactionTargetReader = get_recommendation_repository(session)

    assert reader is repository
    assert isinstance(from_dependency, RecommendationRepository)
    assert inspect.iscoroutinefunction(RecommendationRepository.find_reaction_target)
    assert parameter_kinds(RecommendationRepository.find_reaction_target) == parameter_kinds(
        ReactionTargetReader.find_reaction_target
    )


def test_playback_repository_satisfies_reaction_store_and_reaction_state_reader_ports() -> None:
    """TC-7.2.8: PlaybackRepository는 반응 기록 service의 ReactionStore와 위치 알림 service의
    ReactionStateReader를 함께 만족하고, 의존성 함수가 그것을 만든다(ADR-033, ADR-078).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자(이름으로만 받는 것 포함), 반환 타입이
    포트와 어긋나면 검사가 실패한다. 실행에서는 여섯 기능이 코루틴 함수인지와, 매개변수의 이름과
    받는 방식이 포트와 같은지 본다.
    """
    session = cast(AsyncSession, object())
    repository = PlaybackRepository(session)
    store: ReactionStore = repository
    reader: ReactionStateReader = repository
    from_dependency: ReactionStore = get_playback_repository(session)

    assert store is reader
    assert isinstance(from_dependency, PlaybackRepository)
    for port in (ReactionStore, ReactionStateReader):
        for name in public_methods(port):
            assert inspect.iscoroutinefunction(getattr(PlaybackRepository, name)), name
            assert parameter_kinds(getattr(PlaybackRepository, name)) == parameter_kinds(
                getattr(port, name)
            ), name


def test_fake_reaction_store_satisfies_reaction_store_port() -> None:
    """TC-7.2.8: FakeReactionStore(tests/support/playback.py)는 ReactionStore를 만족한다.

    대입은 pyright가 확인한다. 실행에서는 다섯 기능이 코루틴 함수인지와, 매개변수의 이름과 받는
    방식이 포트와 같은지 본다.
    """
    store: ReactionStore = FakeReactionStore()

    assert isinstance(store, FakeReactionStore)
    for name in public_methods(ReactionStore):
        assert inspect.iscoroutinefunction(getattr(FakeReactionStore, name)), name
        assert parameter_kinds(getattr(FakeReactionStore, name)) == parameter_kinds(
            getattr(ReactionStore, name)
        ), name


def test_fake_reaction_state_reader_satisfies_reaction_state_reader_port() -> None:
    """TC-7.2.8: FakeReactionStateReader(tests/support/playback.py)는 포트를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자, 반환 타입이 포트와 어긋나면 검사가 실패한다.
    실행에서는 기능이 코루틴 함수인지와, 매개변수의 이름과 받는 방식이 포트와 같은지 본다.
    이름으로만 받는 인자를 자리로도 받는 가짜는 pyright가 통과시키므로 실행에서 본다.
    """
    reader: ReactionStateReader = FakeReactionStateReader()

    assert isinstance(reader, FakeReactionStateReader)
    assert inspect.iscoroutinefunction(FakeReactionStateReader.find_reaction_states)
    assert parameter_kinds(FakeReactionStateReader.find_reaction_states) == parameter_kinds(
        ReactionStateReader.find_reaction_states
    )


# --- Spotify 연결 (ADR-073, ADR-075) --------------------------------------------------


def test_spotify_provider_has_exactly_the_five_spotify_methods() -> None:
    """Spotify와 통신하는 포트는 Spotify가 하는 일 다섯을 그대로 가진다(T6.6.2, ADR-075).

    쓸 수 있는 상태의 확인과 동의 화면의 주소는 네트워크에 요청하지 않으므로 동기 함수이고,
    나머지 셋은 코루틴 함수다. 서비스의 이름을 받는 매개변수, 재생이나 검색이나 프로필을 돌려주는
    기능이 없다(ADR-073). 동의 화면의 state는 이름으로만 받는다.
    """
    assert public_methods(SpotifyProvider) == {
        "ensure_configured": ["self"],
        "authorization_url": ["self", "state"],
        "exchange_code": ["self", "code"],
        "is_registered": ["self", "access_token"],
        "refresh_access_token": ["self", "refresh_token"],
    }
    synchronous = {"ensure_configured", "authorization_url"}
    for name in public_methods(SpotifyProvider):
        assert inspect.iscoroutinefunction(getattr(SpotifyProvider, name)) is (
            name not in synchronous
        ), name
    state = inspect.signature(SpotifyProvider.authorization_url).parameters["state"]
    assert state.kind is inspect.Parameter.KEYWORD_ONLY


def test_token_cipher_has_only_the_sync_encrypt_and_decrypt_and_knows_no_service() -> None:
    """암호화 포트는 문자열을 바꾸는 두 기능만 가지며 서비스를 모른다(T6.6.2, ADR-075).

    두 기능은 네트워크에 요청하지 않으므로 동기 함수다. 메서드와 매개변수의 이름에 서비스의 이름이
    없다. Spotify 말고 다른 서비스의 토큰도 같은 포트로 암호화하기 때문이다.
    """
    assert public_methods(TokenCipher) == {
        "encrypt": ["self", "plaintext"],
        "decrypt": ["self", "ciphertext"],
    }
    assert not any(
        inspect.iscoroutinefunction(getattr(TokenCipher, name))
        for name in public_methods(TokenCipher)
    )
    names = [
        name
        for method, parameters in public_methods(TokenCipher).items()
        for name in (method, *parameters)
    ]
    assert not [name for name in names if "spotify" in name.lower()]


def test_spotify_connection_store_takes_only_the_user_the_ciphertext_and_the_scope() -> None:
    """TC-6.7.5(포트 쪽): 연결의 저장소가 받는 것은 사용자의 ID, 암호문, 권한뿐이다.

    ADR-073, ADR-075.

    네 기능은 모두 코루틴 함수다. 넣거나 바꾸는 기능은 같은 타입(str)인 암호문과 권한을 이름으로만
    받는다. 자리로 받으면 뒤바꿔 넘겨도 타입 검사가 잡지 못한다. 평문의 토큰이나 서비스의 이름을
    받는 매개변수가 없으므로, 저장소가 평문을 받아 스스로 암호화할 길이 없다.
    """
    methods = public_methods(SpotifyConnectionStore)
    assert methods == {
        "lock_connection": ["self", "user_id"],
        "upsert_connection": ["self", "user_id", "refresh_token_encrypted", "scope"],
        "update_refresh_token": ["self", "user_id", "refresh_token_encrypted"],
        "delete_connection": ["self", "user_id"],
    }
    assert all(
        inspect.iscoroutinefunction(getattr(SpotifyConnectionStore, name)) for name in methods
    )
    upsert = inspect.signature(SpotifyConnectionStore.upsert_connection).parameters
    assert all(
        upsert[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("refresh_token_encrypted", "scope")
    )
    forbidden = {"service", "provider", "refresh_token", "plaintext"}
    for name, parameters in methods.items():
        assert forbidden.isdisjoint(parameters), name


def test_spotify_port_methods_take_and_return_the_declared_types() -> None:
    # 인자와 반환의 타입을 통째로 견준다. 저장소가 주고받는 토큰은 암호문(str) 하나뿐이고, 새
    # refresh token이 없으면 None으로 알린다(ADR-073).
    assert get_type_hints(SpotifyProvider.ensure_configured) == {"return": type(None)}
    assert get_type_hints(SpotifyProvider.authorization_url) == {"state": str, "return": str}
    assert get_type_hints(SpotifyProvider.exchange_code) == {
        "code": str,
        "return": SpotifyTokens,
    }
    assert get_type_hints(SpotifyProvider.is_registered) == {
        "access_token": str,
        "return": bool,
    }
    assert get_type_hints(SpotifyProvider.refresh_access_token) == {
        "refresh_token": str,
        "return": SpotifyAccessToken,
    }
    assert get_type_hints(TokenCipher.encrypt) == {"plaintext": str, "return": str}
    assert get_type_hints(TokenCipher.decrypt) == {"ciphertext": str, "return": str}
    assert get_type_hints(SpotifyConnectionStore.lock_connection) == {
        "user_id": UUID,
        "return": SpotifyConnection | None,
    }
    assert get_type_hints(SpotifyConnectionStore.upsert_connection) == {
        "user_id": UUID,
        "refresh_token_encrypted": str,
        "scope": str,
        "return": type(None),
    }
    assert get_type_hints(SpotifyConnectionStore.update_refresh_token) == {
        "user_id": UUID,
        "refresh_token_encrypted": str,
        "return": type(None),
    }
    assert get_type_hints(SpotifyConnectionStore.delete_connection) == {
        "user_id": UUID,
        "return": type(None),
    }


_SPOTIFY_ERRORS = (
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    TokenDecryptError,
)


@pytest.mark.parametrize("error", _SPOTIFY_ERRORS, ids=lambda error: error.__name__)
def test_spotify_errors_inherit_exception_directly(error: type[Exception]) -> None:
    # 뒤의 service가 "그 연결을 더는 받지 않는다"(연결을 지운다)와 "일반 실패"(연결을 둔다)를
    # 타입으로 가른다. 한쪽이 다른 쪽의 하위 클래스이면 잡는 순서에 따라 연결이 잘못 지워지거나
    # 남는다(ADR-073).
    assert error.__bases__ == (Exception,)


@pytest.mark.parametrize(
    ("error", "other"),
    list(itertools.permutations(_SPOTIFY_ERRORS, 2)),
    ids=lambda error: error.__name__,
)
def test_spotify_errors_are_not_subclasses_of_each_other(
    error: type[Exception], other: type[Exception]
) -> None:
    assert not issubclass(error, other)


# Spotify 연결의 레코드와 그 필드의 타입. 필드의 이름과 순서, 타입을 통째로 견준다.
_SPOTIFY_RECORDS: list[tuple[Any, dict[str, object]]] = [
    (
        SpotifyTokens(access_token="access-x", refresh_token="refresh-x", scope="streaming"),
        {"access_token": str, "refresh_token": str, "scope": str},
    ),
    (
        SpotifyAccessToken(
            access_token="access-x", expires_in_seconds=1800, refresh_token="refresh-x"
        ),
        {"access_token": str, "expires_in_seconds": int, "refresh_token": str | None},
    ),
    (
        SpotifyConnection(refresh_token_encrypted="enc(refresh-x)", scope="streaming"),
        {"refresh_token_encrypted": str, "scope": str},
    ),
]


@pytest.mark.parametrize(
    ("record", "field_types"),
    _SPOTIFY_RECORDS,
    ids=[type(record).__name__ for record, _ in _SPOTIFY_RECORDS],
)
def test_spotify_records_are_frozen_and_carry_the_declared_fields(
    record: Any, field_types: dict[str, object]
) -> None:
    assert [field.name for field in dataclasses.fields(record)] == list(field_types)
    assert get_type_hints(type(record)) == field_types
    for name in field_types:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, name, "changed")


# 토큰을 담은 레코드와 그 토큰의 값. 레코드가 로그나 예외의 문구에 찍혀도 값이 남지 않아야 한다
# (E6 못 박을 것 (Epic 전역)의 로그 항목).
_RECORDS_WITH_TOKENS: list[tuple[Any, tuple[str, ...], str]] = [
    (
        SpotifyTokens(
            access_token="access-secret-1",
            refresh_token="refresh-secret-1",
            scope="scope-visible-1",
        ),
        ("access-secret-1", "refresh-secret-1"),
        "scope-visible-1",
    ),
    (
        SpotifyAccessToken(
            access_token="access-secret-2",
            expires_in_seconds=1800,
            refresh_token="refresh-secret-2",
        ),
        ("access-secret-2", "refresh-secret-2"),
        "1800",
    ),
    (
        SpotifyConnection(refresh_token_encrypted="enc-secret-3", scope="scope-visible-3"),
        ("enc-secret-3",),
        "scope-visible-3",
    ),
]


@pytest.mark.parametrize(
    ("record", "secrets", "visible"),
    _RECORDS_WITH_TOKENS,
    ids=[type(record).__name__ for record, _, _ in _RECORDS_WITH_TOKENS],
)
def test_spotify_records_hide_their_tokens_from_repr(
    record: Any, secrets: tuple[str, ...], visible: str
) -> None:
    # 전제: 토큰이 아닌 값은 보인다. 그래야 아래가 "repr이 아무것도 보여 주지 않는다"로 초록이
    # 되지 않는다.
    assert visible in repr(record)
    for secret in secrets:
        assert secret not in repr(record)
        assert secret not in str(record)
        assert secret not in repr([record])


@pytest.mark.parametrize(
    ("record", "different"),
    [
        (
            SpotifyTokens(access_token="a", refresh_token="r", scope="s"),
            SpotifyTokens(access_token="b", refresh_token="r", scope="s"),
        ),
        (
            SpotifyTokens(access_token="a", refresh_token="r", scope="s"),
            SpotifyTokens(access_token="a", refresh_token="q", scope="s"),
        ),
        (
            SpotifyAccessToken(access_token="a", expires_in_seconds=1, refresh_token="r"),
            SpotifyAccessToken(access_token="b", expires_in_seconds=1, refresh_token="r"),
        ),
        (
            SpotifyAccessToken(access_token="a", expires_in_seconds=1, refresh_token="r"),
            SpotifyAccessToken(access_token="a", expires_in_seconds=1, refresh_token=None),
        ),
        (
            SpotifyConnection(refresh_token_encrypted="e", scope="s"),
            SpotifyConnection(refresh_token_encrypted="f", scope="s"),
        ),
    ],
)
def test_spotify_records_still_compare_their_tokens(record: Any, different: Any) -> None:
    # repr에서 숨기는 것이 같음의 비교에서 빼는 것이 되면, 테스트가 다른 토큰을 같다고 본다.
    assert record != different
    assert record == dataclasses.replace(record)


def test_fake_spotify_provider_satisfies_spotify_provider_port() -> None:
    """FakeSpotifyProvider(tests/support/spotify.py)는 SpotifyProvider를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 메서드의 이름, 인자(이름으로만 받는 것 포함), 반환 타입이 포트와
    어긋나면 검사가 실패한다. 실행에서는 동기와 코루틴의 구별이 포트와 같은지 본다.
    """
    provider: SpotifyProvider = FakeSpotifyProvider()

    assert isinstance(provider, FakeSpotifyProvider)
    for name in public_methods(SpotifyProvider):
        assert inspect.iscoroutinefunction(
            getattr(FakeSpotifyProvider, name)
        ) is inspect.iscoroutinefunction(getattr(SpotifyProvider, name)), name


def test_fake_token_cipher_satisfies_token_cipher_port() -> None:
    """FakeTokenCipher(tests/support/spotify.py)는 TokenCipher를 구조적으로 만족한다.

    대입은 pyright가 확인한다. 실행에서는 두 메서드가 코루틴 함수가 아닌지 본다.
    """
    cipher: TokenCipher = FakeTokenCipher()

    assert isinstance(cipher, FakeTokenCipher)
    assert not any(
        inspect.iscoroutinefunction(getattr(FakeTokenCipher, name))
        for name in public_methods(TokenCipher)
    )


def test_fake_spotify_connection_store_satisfies_spotify_connection_store_port() -> None:
    """FakeSpotifyConnectionStore(tests/support/spotify.py)는 SpotifyConnectionStore를 만족한다.

    대입은 pyright가 확인한다. 실행에서는 네 메서드가 코루틴 함수인지 본다.
    """
    store: SpotifyConnectionStore = FakeSpotifyConnectionStore()

    assert isinstance(store, FakeSpotifyConnectionStore)
    assert all(
        inspect.iscoroutinefunction(getattr(FakeSpotifyConnectionStore, name))
        for name in public_methods(SpotifyConnectionStore)
    )


def test_spotify_repository_satisfies_spotify_connection_store_port() -> None:
    """SpotifyRepository는 Spotify 연결 service의 SpotifyConnectionStore를 만족하고, 의존성 함수가
    그것을 만든다(ADR-033, ADR-073).

    대입은 pyright가 구조적으로 확인한다. 메서드의 이름, 인자(이름으로만 받는 것 포함), 반환 타입이
    포트와 어긋나면 검사가 실패한다. 실행에서는 네 메서드가 코루틴 함수인지 본다.
    """
    session = cast(AsyncSession, object())
    repository = SpotifyRepository(session)
    store: SpotifyConnectionStore = repository
    from_dependency: SpotifyConnectionStore = get_spotify_repository(session)

    assert store is repository
    assert isinstance(from_dependency, SpotifyRepository)
    assert all(
        inspect.iscoroutinefunction(getattr(SpotifyRepository, name))
        for name in public_methods(SpotifyConnectionStore)
    )
