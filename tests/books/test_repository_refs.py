"""책 저장소(app/books/repository.py)가 언급된 곡의 스트리밍 서비스 곡 ID를 저장하고 읽는지 보는
통합 테스트.

TC-6.1.7, TC-6.1.8(관리자용 읽기 포트 쪽), TC-6.1.12를 docs/backlog/epic-6/testcase.md의 합격
기준대로 확인한다. 저장하는 모양은 docs/ARCHITECTURE.md 6절(직접 언급된 곡)에, 결정은 ADR-068과
ADR-075에 있다.

- 저장된 값은 저장소를 거치지 않고 SQL로 읽는다(`mentioned_tracks::text`를 JSON으로). 저장소가
  저장한 것을 저장소로 다시 읽으면 둘이 함께 틀려도 초록이기 때문이다.
- 기대값은 글자 그대로 적는다. 등록표의 기능(fields_from_refs)으로 기대값을 만들면 저장소와 등록표가
  함께 틀려도 초록이다.
- 항목은 dict로 통째로 견준다. 그래서 키가 "들어 있다"가 아니라 "정확히 이것들이다"를 본다.
- 곡 ID는 tests/support/streaming.py의 ID1만 쓴다(D-68).
- TC-6.1.8의 `SceneReader` 쪽은 그 포트를 저장소에 구현하는 뒤의 step이 같은 변환 함수를 쓰면서
  단언한다. 이 파일은 관리자용 읽기 포트(BookInspector.inspect_chapter)만 본다.
"""

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.admin.validation import validate_book_bundle
from app.books.repository import BooksRepository
from app.core.database import create_engine, create_session_factory
from app.core.ports import (
    BookToStore,
    EmbeddingModelInfo,
    InspectedChapter,
    InspectedScene,
    MentionedTrack,
    StreamingTrackRef,
)
from app.main import create_app
from tests.admin.test_router_integration import add_admin_login, execute, upload
from tests.support.books import normal_book, save_and_commit, sized_book
from tests.support.bundles import normal_bundle, to_read_bundle, to_zip_bytes
from tests.support.statements import recorded_statements
from tests.support.streaming import ID1, add_fake_service, fake_ref

pytestmark = pytest.mark.integration

BOOK_ID = "sample-novel"

# 저장된 항목이 가지는 키. 지금의 등록표에서는 title, artist와 Spotify의 필드 하나다.
STORED_KEYS = {"title", "artist", "spotify_track_id"}


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def scene_in(chapter: InspectedChapter | None, external_id: str) -> InspectedScene:
    assert chapter is not None
    [scene] = [scene for scene in chapter.scenes if scene.external_id == external_id]
    return scene


async def stored_tracks(engine: AsyncEngine, book_id: str, external_id: str) -> Any:
    """그 책의 현재 버전에서 장면 하나의 mentioned_tracks. `::text`로 읽어 JSON으로 푼다."""
    async with engine.connect() as connection:
        [value] = (
            await connection.execute(
                text(
                    "SELECT s.mentioned_tracks::text FROM scenes s "
                    "JOIN book_versions v ON v.id = s.book_version_id "
                    "WHERE v.book_id = :book_id AND v.is_current AND s.external_id = :external_id"
                ),
                {"book_id": book_id, "external_id": external_id},
            )
        ).scalars()
    return json.loads(value)


async def overwrite_tracks(engine: AsyncEngine, external_id: str, tracks_json: str) -> None:
    """정상 책의 장면 하나의 mentioned_tracks를 SQL로 tracks_json(JSON의 글자)으로 바꾼다."""
    async with engine.begin() as connection:
        result = await connection.execute(
            text(
                "UPDATE scenes SET mentioned_tracks = CAST(:tracks AS jsonb) "
                "WHERE external_id = :external_id"
            ),
            {"tracks": tracks_json, "external_id": external_id},
        )
    assert result.rowcount == 1


# --- TC-6.1.7 적재한 곡 ID의 저장과 읽기 ----------------------------------------------------

# TC-6.1.4의 장면. 곡 ID를 적지 않은 곡, null로 적은 곡, ID1을 적은 곡, 다시 ID1을 적은 곡이다.
# 둘째와 넷째 곡은 artist를 적지 않는다.
FOUR_TRACKS: list[dict[str, Any]] = [
    {"title": "Song A", "artist": "Artist A"},
    {"title": "Song B", "spotify_track_id": None},
    {"title": "Song C", "artist": "Artist C", "spotify_track_id": ID1},
    {"title": "Song D", "spotify_track_id": ID1},
]


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def inspect_chapter(url: str, chapter_no: int) -> InspectedChapter | None:
    """앱과 다른 엔진의 새 세션에서 관리자용 읽기 포트로 정상 책의 버전 1의 챕터를 읽는다."""

    async def run() -> InspectedChapter | None:
        engine = create_engine(url)
        try:
            async with create_session_factory(engine)() as session:
                return await BooksRepository(session).inspect_chapter(BOOK_ID, 1, chapter_no)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_uploaded_track_ids_are_stored_under_every_registry_key_and_read_back(
    clean_db: str, client: TestClient
) -> None:
    """TC-6.1.7: 적재는 200이고, 항목마다 키가 정확히 셋이며, 읽은 곡이 저장한 것과 같다."""
    draft = normal_bundle()
    draft.scenes[1]["mentioned_tracks"] = FOUR_TRACKS
    token = add_admin_login(clean_db)

    response = upload(client, token, to_zip_bytes(draft))

    # 적재 경로의 상태 코드와 응답은 그대로다(docs/API.md 4.9절). 이 필드는 무시한 필드가 아니다.
    assert response.status_code == 200, response.text
    assert response.json() == {
        "bundle_type": "book",
        "book": {"id": BOOK_ID, "version_no": 1},
        "ignored_fields": [],
        "normalized_embeddings": [],
    }

    [row] = execute(
        clean_db,
        "SELECT s.mentioned_tracks::text AS tracks FROM scenes s "
        "JOIN book_versions v ON v.id = s.book_version_id "
        "WHERE v.book_id = :book_id AND v.version_no = 1 AND s.external_id = 's2'",
        book_id=BOOK_ID,
    )
    stored = json.loads(row["tracks"])
    # 값이 없어도 키를 빼지 않고 null이다. 순서와 수는 적은 그대로이며 같은 ID의 곡을 줄이지 않는다.
    assert stored == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": None},
        {"title": "Song B", "artist": None, "spotify_track_id": None},
        {"title": "Song C", "artist": "Artist C", "spotify_track_id": ID1},
        {"title": "Song D", "artist": None, "spotify_track_id": ID1},
    ]
    assert [set(item) for item in stored] == [STORED_KEYS] * 4

    chapter = inspect_chapter(clean_db, 1)

    assert chapter is not None
    assert [scene.external_id for scene in chapter.scenes] == ["s1", "s2"]
    assert scene_in(chapter, "s2") == InspectedScene(
        external_id="s2",
        start_sentence_idx=4,
        end_sentence_idx=5,
        caption="warm acoustic guitar, tender and wistful",
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        mentioned_tracks=(
            MentionedTrack(title="Song A", artist="Artist A", refs=()),
            MentionedTrack(title="Song B", artist=None, refs=()),
            MentionedTrack(title="Song C", artist="Artist C", refs=(spotify(ID1),)),
            MentionedTrack(title="Song D", artist=None, refs=(spotify(ID1),)),
        ),
        embedding_models=("muq-mulan",),
    )
    # 언급된 곡이 없는 장면은 지금처럼 빈 목록이다.
    assert scene_in(chapter, "s1").mentioned_tracks == ()


# --- TC-6.1.8 곡 ID를 받기 전에 적재된 장면 ---------------------------------------------------


async def test_items_without_registry_keys_read_as_tracks_without_refs(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.1.8(관리자용 읽기 포트): 키가 없는 항목은 오류 없이 쌍이 없는 곡이다.

    둘째 항목은 artist 키까지 없다. `track["spotify_track_id"]`나 `track["artist"]`처럼 읽는 구현은
    KeyError를 낸다. 같은 세션으로 다른 챕터를 이어서 읽어, 앞의 읽기가 트랜잭션을 망가뜨리지
    않았음을 본다.
    """
    await save_and_commit(db_session_factory, normal_book())
    await overwrite_tracks(
        db_engine, "s2", '[{"title": "Old Song", "artist": null}, {"title": "Older Song"}]'
    )
    old_tracks = (
        MentionedTrack(title="Old Song", artist=None, refs=()),
        MentionedTrack(title="Older Song", artist=None, refs=()),
    )

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.inspect_chapter(BOOK_ID, 1, 1)
        second = await repository.inspect_chapter(BOOK_ID, 1, 2)

    assert scene_in(first, "s2").mentioned_tracks == old_tracks
    assert second is not None
    assert [scene.external_id for scene in second.scenes] == ["s2", "s3"]
    assert scene_in(second, "s2").mentioned_tracks == old_tracks
    # 저장된 값은 읽기가 고치지 않는다(마이그레이션도 없다).
    assert await stored_tracks(db_engine, BOOK_ID, "s2") == [
        {"title": "Old Song", "artist": None},
        {"title": "Older Song"},
    ]


# --- 형식이 틀린 값이 저장되어 있을 때 ----------------------------------------------------------


@pytest.mark.parametrize(
    "tracks_json",
    [
        '[{"title": "Odd Song", "artist": null, "spotify_track_id": "not-an-id"}]',
        '[{"title": "Odd Song", "artist": null, "spotify_track_id": 123}]',
        f'[{{"title": "Odd Song", "artist": null, "spotify_track_id": ["{ID1}"]}}]',
    ],
    ids=["not-an-id", "integer", "list"],
)
async def test_malformed_stored_track_id_reads_as_a_track_without_refs(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    tracks_json: str,
) -> None:
    """SQL로 넣은 형식이 틀린 곡 ID는 예외 없이 쌍이 없는 곡으로 읽힌다.

    읽기는 형식을 따지지 않는다. 형식의 검사는 적재할 때 검증 로직이 끝낸 일이다.
    """
    await save_and_commit(db_session_factory, normal_book())
    await overwrite_tracks(db_engine, "s2", tracks_json)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.inspect_chapter(BOOK_ID, 1, 1)
        second = await repository.inspect_chapter(BOOK_ID, 1, 2)

    odd = (MentionedTrack(title="Odd Song", artist=None, refs=()),)
    assert scene_in(first, "s2").mentioned_tracks == odd
    assert scene_in(second, "s2").mentioned_tracks == odd


# --- TC-6.1.12 등록표에 더한 서비스 ---------------------------------------------------------

REGISTERED = [EmbeddingModelInfo(name="muq-mulan", dim=512)]


def validated_book_with_fake_service_tracks() -> BookToStore:
    """TC-6.1.11의 첫 묶음을 검증한 책. 표에 가짜 서비스가 있을 때 불러야 오류가 없다.

    첫 곡에는 가짜 서비스의 필드를 Spotify의 필드보다 먼저 적는다. 쌍을 항목에 적힌 순서나 저장된
    JSON의 키 순서로 만드는 구현은 등록표의 순서와 어긋나 드러난다.
    """
    draft = normal_bundle()
    draft.scenes[1]["mentioned_tracks"] = [
        {"title": "Song A", "artist": "Artist A", "fake_track_id": "f123", "spotify_track_id": ID1},
        {"title": "Song B"},
    ]
    result = validate_book_bundle(
        to_read_bundle(draft), registered_models=REGISTERED, accepted_schema_version_no=1
    )
    assert result.errors == (), result.errors
    assert result.book is not None
    return result.book


async def test_fields_of_a_service_added_to_the_registry_are_stored_and_read_back(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-6.1.12: 표에 줄을 더하면 저장소를 고치지 않아도 그 필드를 저장하고 등록표의 순서로 읽는다.

    표는 monkeypatch.context()로 바꿨다가 블록을 나오며 되돌린다. clean_db가 같은 monkeypatch로
    바꾼 환경 변수는 되돌리지 않는다. 표를 되돌린 뒤 같은 장면을 다시 읽으면 표에 없는 키는 읽지
    않는다.
    """
    with monkeypatch.context() as patch:
        add_fake_service(patch)
        await save_and_commit(db_session_factory, validated_book_with_fake_service_tracks())

        stored = await stored_tracks(db_engine, BOOK_ID, "s2")
        async with db_session_factory() as session:
            chapter = await BooksRepository(session).inspect_chapter(BOOK_ID, 1, 1)

    assert stored == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1, "fake_track_id": "f123"},
        {"title": "Song B", "artist": None, "spotify_track_id": None, "fake_track_id": None},
    ]
    assert scene_in(chapter, "s2").mentioned_tracks == (
        MentionedTrack(title="Song A", artist="Artist A", refs=(spotify(ID1), fake_ref("f123"))),
        MentionedTrack(title="Song B", artist=None, refs=()),
    )

    async with db_session_factory() as session:
        restored = await BooksRepository(session).inspect_chapter(BOOK_ID, 1, 1)

    assert scene_in(restored, "s2").mentioned_tracks == (
        MentionedTrack(title="Song A", artist="Artist A", refs=(spotify(ID1),)),
        MentionedTrack(title="Song B", artist=None, refs=()),
    )


# --- SQL 문장의 수 --------------------------------------------------------------------------


def with_track_ids(book: BookToStore) -> BookToStore:
    """장면마다 곡 ID가 든 언급된 곡 둘을 담은 책. 챕터와 장면의 수는 그대로다."""
    tracks = (
        MentionedTrack(title="Song A", artist="Artist A", refs=(spotify(ID1),)),
        MentionedTrack(title="Song B", artist=None, refs=(spotify(ID1),)),
    )
    return replace(
        book, scenes=tuple(replace(scene, mentioned_tracks=tracks) for scene in book.scenes)
    )


async def test_track_ids_add_no_statements_to_saving_and_reading(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """곡 ID가 든 장면이 여럿인 책의 저장과 챕터 읽기가 보내는 문장은, 곡이 없는 같은 크기의 책과
    같다.

    견주는 책에는 언급된 곡이 아예 없다. 그래서 곡마다 문장을 보내는 구현도, 서비스마다 문장을
    보내는 구현도 문장의 수로 드러난다. 값은 매개변수로 가므로 문장의 글자까지 같다.
    """
    plain = sized_book("plain-book", chapter_count=4, scene_count=20)
    with_ids = with_track_ids(sized_book("ids-book", chapter_count=4, scene_count=20))

    async def save(book: BookToStore) -> list[str]:
        async with db_session_factory() as session:
            async with recorded_statements(db_engine) as statements:
                await BooksRepository(session).save_book_version(book)
            await session.commit()
        return statements

    async def read(book_id: str) -> tuple[list[str], InspectedChapter | None]:
        async with db_session_factory() as session:
            async with recorded_statements(db_engine) as statements:
                chapter = await BooksRepository(session).inspect_chapter(book_id, 1, 1)
        return statements, chapter

    saved_plain = await save(plain)
    saved_with_ids = await save(with_ids)
    read_plain, chapter_plain = await read(plain.id)
    read_with_ids, chapter_with_ids = await read(with_ids.id)

    # 전제: 두 책을 제대로 저장하고 읽었다. 곡 ID가 든 책은 읽은 곡에 쌍이 있다.
    assert chapter_plain is not None
    assert chapter_with_ids is not None
    assert len(chapter_plain.scenes) == len(chapter_with_ids.scenes) == 5
    assert all(scene.mentioned_tracks == () for scene in chapter_plain.scenes)
    assert all(
        [track.refs for track in scene.mentioned_tracks] == [(spotify(ID1),)] * 2
        for scene in chapter_with_ids.scenes
    )
    assert await stored_tracks(db_engine, with_ids.id, "z0") == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1},
        {"title": "Song B", "artist": None, "spotify_track_id": ID1},
    ]

    assert len(saved_with_ids) == len(saved_plain)
    assert saved_with_ids == saved_plain
    assert len(read_with_ids) == len(read_plain) == 2
    assert read_with_ids == read_plain
