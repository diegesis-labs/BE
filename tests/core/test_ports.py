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
    ReadingPosition,
    ReadingProgressStore,
    RecommendationStore,
    SavedTrackVersion,
    SceneReader,
    SceneSpan,
    SegmentMatch,
    SegmentToStore,
    SignedUrl,
    StreamingService,
    StreamingTrackRef,
    TrackInspector,
    TrackSort,
    TrackToStore,
    VectorSearch,
)
from app.music.repository import MusicRepository, get_music_repository
from app.recommendation.repository import (
    RecommendationRepository,
    get_recommendation_repository,
)
from tests.support.books import FakeBookInspector, FakeBookReader
from tests.support.music import FakeMusicStore, FakeObjectStorage, FakeTrackInspector
from tests.support.reading_progress import FakeReadingProgressStore
from tests.support.recommendation import (
    FakeRecommendationStore,
    FakeSceneReader,
    FakeVectorSearch,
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

    싫어요한 구간을 빼는 조건은 반응 기록 Epic이 포트를 고치며 넣는다. 벡터 검색의 어댑터를
    app/adapters/에 따로 두지 않는다(ADR-070).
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
