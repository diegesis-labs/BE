"""책 조회의 도우미(tests/support/books.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 그래서 가짜가
넘겨받은 값으로만 답하는지, 불린 내용을 빠짐없이 남기는지를 여기서 본다.

저장할 책이 testcase.md 머리의 책과 다르면, 그 책으로 기대하는 값을 꺼내는 repository와 경로의
테스트가 testcase.md와 다른 것을 확인하게 된다. 그래서 책이 머리에 적힌 값과 수를 그대로 갖는지도
여기서 본다.
"""

import asyncio
import struct
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import create_engine
from app.core.ports import (
    BookListEntry,
    BookOutline,
    BookToStore,
    ChapterBody,
    ChapterOutline,
    ChapterToStore,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedVersion,
    InspectedVersionEntry,
    MentionedTrack,
)
from tests.support.books import (
    BOOKS_LOADED_TOGETHER,
    INEXACT_LABELS,
    FakeBookInspector,
    FakeBookReader,
    another_book,
    normal_book,
    old_book,
    save_and_commit,
    sized_book,
    store_book,
    with_reversed_scene_ids,
)


def outline(book_id: str, *, author: str | None, chapter_count: int) -> BookOutline:
    return BookOutline(
        id=book_id,
        title=f"{book_id}의 제목",
        author=author,
        language="ko",
        version_no=2,
        chapters=tuple(
            ChapterOutline(
                chapter_no=no,
                title=f"제{no}장",
                first_sentence_idx=(no - 1) * 10,
                last_sentence_idx=no * 10 - 1,
            )
            for no in range(1, chapter_count + 1)
        ),
    )


def body(book_id: str, chapter_no: int) -> ChapterBody:
    return ChapterBody(
        book_id=book_id,
        version_no=2,
        chapter_no=chapter_no,
        title=f"{book_id}의 제{chapter_no}장",
        paragraphs=[
            {"paragraph_idx": 0, "sentences": [{"idx": 0, "text": f"{book_id} {chapter_no}"}]}
        ],
    )


async def test_fake_book_reader_answers_nothing_by_default() -> None:
    reader = FakeBookReader()

    assert await reader.list_books() == []
    assert await reader.get_book("sample-novel") is None
    assert await reader.get_chapter("sample-novel", 1) is None
    assert reader.calls == [
        ("list_books",),
        ("get_book", "sample-novel"),
        ("get_chapter", "sample-novel", 1),
    ]


async def test_fake_book_reader_lists_entries_in_given_order_with_chapter_counts() -> None:
    # 받은 순서가 id의 순서와 다르게 둔다. 가짜가 정렬하면 이 테스트가 실패한다.
    reader = FakeBookReader(
        books=[
            outline("sample-novel", author="견본 작가", chapter_count=3),
            outline("another-book", author=None, chapter_count=1),
        ]
    )

    entries = await reader.list_books()

    assert entries == [
        BookListEntry(
            id="sample-novel",
            title="sample-novel의 제목",
            author="견본 작가",
            language="ko",
            chapter_count=3,
        ),
        BookListEntry(
            id="another-book",
            title="another-book의 제목",
            author=None,
            language="ko",
            chapter_count=1,
        ),
    ]
    assert reader.calls == [("list_books",)]


async def test_fake_book_reader_returns_the_given_book_itself_or_none() -> None:
    sample = outline("sample-novel", author="견본 작가", chapter_count=3)
    another = outline("another-book", author=None, chapter_count=1)
    reader = FakeBookReader(books=[sample, another])

    assert await reader.get_book("another-book") is another
    assert await reader.get_book("sample-novel") is sample
    assert await reader.get_book("no-such-book") is None
    assert reader.calls == [
        ("get_book", "another-book"),
        ("get_book", "sample-novel"),
        ("get_book", "no-such-book"),
    ]


async def test_fake_book_reader_matches_chapters_by_both_book_id_and_chapter_no() -> None:
    # 같은 번호의 챕터가 다른 책에도 있다. 번호만 보거나 책만 보면 다른 챕터를 돌려준다.
    sample_1 = body("sample-novel", 1)
    sample_2 = body("sample-novel", 2)
    another_1 = body("another-book", 1)
    reader = FakeBookReader(chapters=[sample_1, another_1, sample_2])

    assert await reader.get_chapter("sample-novel", 2) is sample_2
    assert await reader.get_chapter("another-book", 1) is another_1
    assert await reader.get_chapter("sample-novel", 1) is sample_1
    assert await reader.get_chapter("another-book", 2) is None
    assert await reader.get_chapter("no-such-book", 1) is None
    assert reader.calls == [
        ("get_chapter", "sample-novel", 2),
        ("get_chapter", "another-book", 1),
        ("get_chapter", "sample-novel", 1),
        ("get_chapter", "another-book", 2),
        ("get_chapter", "no-such-book", 1),
    ]


async def test_fake_book_reader_does_not_answer_chapters_from_books_or_books_from_chapters() -> (
    None
):
    # 책과 챕터는 따로 넘겨받는다. 책만 있으면 챕터가 없고, 챕터만 있으면 책이 없다.
    only_book = FakeBookReader(books=[outline("sample-novel", author=None, chapter_count=3)])
    only_chapter = FakeBookReader(chapters=[body("sample-novel", 1)])

    assert await only_book.get_chapter("sample-novel", 1) is None
    assert await only_chapter.get_book("sample-novel") is None
    assert await only_chapter.list_books() == []


# --- FakeBookInspector ------------------------------------------------------------------


def at(day: int) -> datetime:
    return datetime(2026, 11, day, 2, 14, 7, tzinfo=UTC)


def inspected_book(
    book_id: str, *, author: str | None, versions: list[tuple[int, bool]]
) -> InspectedBook:
    return InspectedBook(
        id=book_id,
        title=f"{book_id}의 제목",
        author=author,
        language="ko",
        created_at=at(1),
        updated_at=at(max((no for no, _ in versions), default=1)),
        versions=tuple(
            InspectedVersionEntry(version_no=no, is_current=current, created_at=at(no))
            for no, current in versions
        ),
    )


def inspected_version(book_id: str, version_no: int) -> InspectedVersion:
    return InspectedVersion(
        book_id=book_id,
        version_no=version_no,
        is_current=False,
        created_at=at(version_no),
        chapter_count=0,
        sentence_count=0,
        scene_count=0,
        chapters=(),
        embedding_models=(),
    )


def inspected_chapter(book_id: str, version_no: int, chapter_no: int) -> InspectedChapter:
    return InspectedChapter(
        book_id=book_id,
        version_no=version_no,
        chapter_no=chapter_no,
        title=f"{book_id} {version_no}의 제{chapter_no}장",
        first_sentence_idx=0,
        last_sentence_idx=0,
        paragraphs=[{"paragraph_idx": 0, "sentences": [{"idx": 0, "text": "문장."}]}],
        scenes=(),
    )


async def test_fake_book_inspector_answers_nothing_by_default() -> None:
    inspector = FakeBookInspector()

    assert await inspector.inspect_books() == []
    assert await inspector.inspect_book("sample-novel") is None
    assert await inspector.inspect_version("sample-novel", 1) is None
    assert await inspector.inspect_chapter("sample-novel", 1, 1) is None
    assert inspector.calls == [
        ("inspect_books",),
        ("inspect_book", "sample-novel"),
        ("inspect_version", "sample-novel", 1),
        ("inspect_chapter", "sample-novel", 1, 1),
    ]


async def test_fake_book_inspector_lists_entries_in_given_order_with_version_numbers() -> None:
    # 받은 순서가 id의 순서와 다르게 둔다. 가짜가 정렬하면 이 테스트가 실패한다. 최신 버전이
    # 가장 큰 번호도 첫 번호도 아닌 책을 두어, is_current가 아닌 것으로 고르면 실패하게 한다.
    sample = inspected_book(
        "sample-novel", author="견본 작가", versions=[(3, False), (2, True), (1, False)]
    )
    another = inspected_book("another-book", author=None, versions=[(1, True)])
    inspector = FakeBookInspector(books=[sample, another])

    entries = await inspector.inspect_books()

    assert entries == [
        InspectedBookEntry(
            id="sample-novel",
            title="sample-novel의 제목",
            author="견본 작가",
            language="ko",
            current_version_no=2,
            version_count=3,
            created_at=at(1),
            updated_at=at(3),
        ),
        InspectedBookEntry(
            id="another-book",
            title="another-book의 제목",
            author=None,
            language="ko",
            current_version_no=1,
            version_count=1,
            created_at=at(1),
            updated_at=at(1),
        ),
    ]
    assert inspector.calls == [("inspect_books",)]


@pytest.mark.parametrize("versions", [[], [(2, False), (1, False)], [(2, True), (1, True)]])
async def test_fake_book_inspector_refuses_a_book_without_exactly_one_current_version(
    versions: list[tuple[int, bool]],
) -> None:
    inspector = FakeBookInspector(
        books=[inspected_book("sample-novel", author=None, versions=versions)]
    )

    with pytest.raises(ValueError, match="sample-novel"):
        await inspector.inspect_books()


async def test_fake_book_inspector_returns_the_given_book_itself_or_none() -> None:
    sample = inspected_book("sample-novel", author="견본 작가", versions=[(2, True), (1, False)])
    another = inspected_book("another-book", author=None, versions=[(1, True)])
    inspector = FakeBookInspector(books=[sample, another])

    assert await inspector.inspect_book("another-book") is another
    assert await inspector.inspect_book("sample-novel") is sample
    assert await inspector.inspect_book("no-such-book") is None
    assert inspector.calls == [
        ("inspect_book", "another-book"),
        ("inspect_book", "sample-novel"),
        ("inspect_book", "no-such-book"),
    ]


async def test_fake_book_inspector_matches_versions_by_both_book_id_and_version_no() -> None:
    # 같은 번호의 버전이 다른 책에도 있다. 번호만 보거나 책만 보면 다른 버전을 돌려준다.
    sample_1 = inspected_version("sample-novel", 1)
    sample_2 = inspected_version("sample-novel", 2)
    another_1 = inspected_version("another-book", 1)
    inspector = FakeBookInspector(versions=[sample_2, another_1, sample_1])

    assert await inspector.inspect_version("sample-novel", 1) is sample_1
    assert await inspector.inspect_version("another-book", 1) is another_1
    assert await inspector.inspect_version("sample-novel", 2) is sample_2
    assert await inspector.inspect_version("another-book", 2) is None
    assert await inspector.inspect_version("no-such-book", 1) is None
    assert inspector.calls == [
        ("inspect_version", "sample-novel", 1),
        ("inspect_version", "another-book", 1),
        ("inspect_version", "sample-novel", 2),
        ("inspect_version", "another-book", 2),
        ("inspect_version", "no-such-book", 1),
    ]


async def test_fake_book_inspector_matches_chapters_by_book_id_version_no_and_chapter_no() -> None:
    # (2, 3)과 (3, 2)가 함께 있다. 두 번호를 바꿔 보면 다른 챕터를 돌려준다. 같은 번호의 챕터가
    # 다른 책에도 있다.
    v2_c3 = inspected_chapter("sample-novel", 2, 3)
    v3_c2 = inspected_chapter("sample-novel", 3, 2)
    v2_c1 = inspected_chapter("sample-novel", 2, 1)
    another = inspected_chapter("another-book", 2, 3)
    inspector = FakeBookInspector(chapters=[v3_c2, another, v2_c1, v2_c3])

    assert await inspector.inspect_chapter("sample-novel", 2, 3) is v2_c3
    assert await inspector.inspect_chapter("sample-novel", 3, 2) is v3_c2
    assert await inspector.inspect_chapter("another-book", 2, 3) is another
    assert await inspector.inspect_chapter("sample-novel", 2, 1) is v2_c1
    assert await inspector.inspect_chapter("sample-novel", 1, 1) is None
    assert await inspector.inspect_chapter("sample-novel", 2, 2) is None
    assert await inspector.inspect_chapter("another-book", 3, 2) is None
    assert inspector.calls == [
        ("inspect_chapter", "sample-novel", 2, 3),
        ("inspect_chapter", "sample-novel", 3, 2),
        ("inspect_chapter", "another-book", 2, 3),
        ("inspect_chapter", "sample-novel", 2, 1),
        ("inspect_chapter", "sample-novel", 1, 1),
        ("inspect_chapter", "sample-novel", 2, 2),
        ("inspect_chapter", "another-book", 3, 2),
    ]


async def test_fake_book_inspector_does_not_answer_one_kind_from_another() -> None:
    # 책, 버전, 챕터는 따로 넘겨받는다. 책만 있으면 버전과 챕터가 없고, 버전만 있으면 책과 챕터가
    # 없고, 챕터만 있으면 책과 버전이 없다.
    only_book = FakeBookInspector(
        books=[inspected_book("sample-novel", author=None, versions=[(1, True)])]
    )
    only_version = FakeBookInspector(versions=[inspected_version("sample-novel", 1)])
    only_chapter = FakeBookInspector(chapters=[inspected_chapter("sample-novel", 1, 1)])

    assert await only_book.inspect_version("sample-novel", 1) is None
    assert await only_book.inspect_chapter("sample-novel", 1, 1) is None
    assert await only_version.inspect_books() == []
    assert await only_version.inspect_book("sample-novel") is None
    assert await only_version.inspect_chapter("sample-novel", 1, 1) is None
    assert await only_chapter.inspect_book("sample-novel") is None
    assert await only_chapter.inspect_version("sample-novel", 1) is None


# --- 저장할 책 --------------------------------------------------------------------------


def paragraphs_of(chapter: ChapterToStore) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], chapter.content["paragraphs"])


def sentence_idxs_by_paragraph(chapter: ChapterToStore) -> list[list[int]]:
    """챕터의 문단마다 그 문단의 문장 인덱스 목록."""
    return [
        [sentence["idx"] for sentence in paragraph["sentences"]]
        for paragraph in paragraphs_of(chapter)
    ]


def sentence_texts(book: BookToStore) -> dict[int, str]:
    """책의 모든 문장. 문장 인덱스에서 본문으로."""
    return {
        sentence["idx"]: sentence["text"]
        for chapter in book.chapters
        for paragraph in paragraphs_of(chapter)
        for sentence in paragraph["sentences"]
    }


def overlapping_scene_counts(book: BookToStore) -> list[int]:
    """챕터마다 그 챕터에 걸친 장면의 수. 양 끝의 문장도 범위에 든다(E4 S4.4)."""
    return [
        sum(
            1
            for scene in book.scenes
            if scene.start_sentence_idx <= chapter.last_sentence_idx
            and scene.end_sentence_idx >= chapter.first_sentence_idx
        )
        for chapter in book.chapters
    ]


def assert_well_formed(book: BookToStore) -> None:
    """적재 경로가 저장할 수 있는 모양인지 본다.

    챕터 번호는 1부터 이어지고 챕터의 문장 범위는 0부터 빈틈없이 이어진다. 문단의 번호는 챕터마다
    0부터 세고, 문단의 문장은 그 챕터의 범위를 차례대로 덮는다. 장면은 책의 문장 안에 있고 ID가
    겹치지 않는다. 장면의 벡터는 모두 512차원이다.
    """
    assert [chapter.chapter_no for chapter in book.chapters] == list(
        range(1, len(book.chapters) + 1)
    )
    next_idx = 0
    for chapter in book.chapters:
        assert chapter.first_sentence_idx == next_idx
        assert [paragraph["paragraph_idx"] for paragraph in paragraphs_of(chapter)] == list(
            range(len(paragraphs_of(chapter)))
        )
        assert [idx for idxs in sentence_idxs_by_paragraph(chapter) for idx in idxs] == list(
            range(chapter.first_sentence_idx, chapter.last_sentence_idx + 1)
        )
        assert all(
            set(paragraph) == {"paragraph_idx", "sentences"} for paragraph in paragraphs_of(chapter)
        )
        next_idx = chapter.last_sentence_idx + 1
    assert len({scene.external_id for scene in book.scenes}) == len(book.scenes)
    for scene in book.scenes:
        assert 0 <= scene.start_sentence_idx <= scene.end_sentence_idx < next_idx
        assert all(len(values) == 512 for values in scene.embeddings.values())


def test_normal_book_is_the_normal_book_of_the_testcase_header() -> None:
    book = normal_book()

    assert_well_formed(book)
    assert (book.id, book.title, book.author, book.language) == (
        "sample-novel",
        "견본 소설",
        "견본 작가",
        "ko",
    )
    assert [
        (chapter.chapter_no, chapter.title, chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in book.chapters
    ] == [(1, "제1장", 0, 5), (2, "제2장", 6, 9), (3, "제3장", 10, 11)]
    assert [sentence_idxs_by_paragraph(chapter) for chapter in book.chapters] == [
        [[0, 1, 2], [3, 4, 5]],
        [[6, 7], [8, 9]],
        [[10, 11]],
    ]
    # testcase.md가 이 책으로 기대하는 수: 챕터 3, 문장 12, 장면 3, 챕터별 장면 2, 2, 0.
    assert len(book.chapters) == 3
    assert sorted(sentence_texts(book)) == list(range(12))
    assert len(set(sentence_texts(book).values())) == 12
    assert len(book.scenes) == 3
    assert overlapping_scene_counts(book) == [2, 2, 0]


def test_normal_book_scenes_carry_the_labels_tracks_and_vectors_of_the_header() -> None:
    s1, s2, s3 = normal_book().scenes

    assert [
        (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx)
        for scene in (s1, s2, s3)
    ] == [
        ("s1", 0, 2),
        ("s2", 4, 7),
        ("s3", 8, 9),
    ]
    assert (s1.valence, s1.arousal, s1.tags, s1.gems, s1.mentioned_tracks) == (
        0.25,
        -0.5,
        ("calm", "nostalgic"),
        ("nostalgia",),
        (),
    )
    assert (s2.valence, s2.arousal, s2.tags, s2.gems) == (None, None, None, None)
    assert s2.mentioned_tracks == (
        MentionedTrack(title="Norwegian Wood (This Bird Has Flown)", artist="The Beatles"),
        MentionedTrack(title="Michelle", artist=None),
    )
    assert (s3.valence, s3.arousal, s3.tags, s3.gems, s3.mentioned_tracks) == (
        None,
        None,
        None,
        None,
        (),
    )
    # 캡션은 장면마다 다른 영어 문장이다.
    captions = [scene.caption for scene in (s1, s2, s3)]
    assert len(set(captions)) == 3
    assert all(caption.isascii() and " " in caption for caption in captions)
    # 벡터는 장면마다 두 모델이 하나씩이고 test-random을 먼저 넣으며, 값은 장면과 모델마다 다르다.
    assert [list(scene.embeddings) for scene in (s1, s2, s3)] == [["test-random", "muq-mulan"]] * 3
    vectors = [tuple(values) for scene in (s1, s2, s3) for values in scene.embeddings.values()]
    assert len(set(vectors)) == 6


def test_old_book_shares_the_id_but_differs_in_title_chapters_texts_and_scenes() -> None:
    old, normal = old_book(), normal_book()

    assert_well_formed(old)
    assert (old.id, old.title, old.author, old.language) == (
        "sample-novel",
        "견본 소설 초고",
        None,
        "ko",
    )
    assert [
        (chapter.chapter_no, chapter.title, chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in old.chapters
    ] == [(1, "첫 장", 0, 5), (2, "둘째 장", 6, 9)]
    # 같은 인덱스의 문장이라도 본문은 정상 책과 모두 다르다. 옛 버전의 본문을 읽으면 드러나야 한다.
    old_texts, normal_texts = sentence_texts(old), sentence_texts(normal)
    assert sorted(old_texts) == list(range(10))
    assert all(old_texts[idx] != normal_texts[idx] for idx in old_texts)
    assert set(old_texts.values()).isdisjoint(normal_texts.values())
    [scene] = old.scenes
    assert (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx) == ("old1", 0, 1)
    assert list(scene.embeddings) == ["muq-mulan"]
    assert overlapping_scene_counts(old) == [1, 0]


def test_another_book_has_one_chapter_and_one_scene_and_no_author() -> None:
    book = another_book()

    assert_well_formed(book)
    assert (book.id, book.author) == ("another-book", None)
    assert [
        (chapter.chapter_no, chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in book.chapters
    ] == [(1, 0, 1)]
    assert len(book.scenes) == 1
    assert set(sentence_texts(book).values()).isdisjoint(sentence_texts(normal_book()).values())


def test_stored_books_are_new_objects_on_every_call() -> None:
    # 한 테스트가 받은 책의 본문을 고쳐도 다음에 받는 책은 그대로여야 한다.
    for make in (normal_book, old_book, another_book):
        first, second = make(), make()
        assert first == second
        assert first.chapters[0].content is not second.chapters[0].content


@pytest.mark.parametrize(
    ("chapter_count", "scene_count", "per_chapter"),
    [(3, 3, 2), (40, 40, 2), (40, 400, 10), (2, 0, 2)],
)
def test_sized_book_has_the_given_numbers_of_chapters_and_scenes(
    chapter_count: int, scene_count: int, per_chapter: int
) -> None:
    book = sized_book("big-book", chapter_count=chapter_count, scene_count=scene_count)

    assert_well_formed(book)
    assert book.id == "big-book"
    assert len(book.chapters) == chapter_count
    assert len(book.scenes) == scene_count
    texts = sentence_texts(book)
    assert sorted(texts) == list(range(chapter_count * per_chapter))
    assert len(set(texts.values())) == len(texts)
    assert all(len(paragraphs_of(chapter)) == 1 for chapter in book.chapters)
    assert sum(overlapping_scene_counts(book)) == scene_count
    assert all(list(scene.embeddings) == ["test-random", "muq-mulan"] for scene in book.scenes)


@pytest.mark.integration
async def test_save_and_commit_stores_each_book_in_its_own_committed_transaction(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    # 저장한 것이 다른 연결에서 보여야 커밋한 것이다. 따로 저장한 책은 created_at이 서로 다르다.
    assert await save_and_commit(db_session_factory, old_book()) == 1
    assert await save_and_commit(db_session_factory, another_book()) == 1
    assert await save_and_commit(db_session_factory, normal_book()) == 2

    async with db_engine.connect() as connection:
        books = (
            await connection.execute(
                text("SELECT id, title, created_at FROM books ORDER BY created_at")
            )
        ).all()
        versions = (
            await connection.execute(
                text(
                    "SELECT book_id, version_no, is_current FROM book_versions "
                    "ORDER BY book_id, version_no"
                )
            )
        ).all()
    assert [(row.id, row.title) for row in books] == [
        ("sample-novel", "견본 소설"),
        ("another-book", "등대지기"),
    ]
    assert books[0].created_at < books[1].created_at
    assert [tuple(row) for row in versions] == [
        ("another-book", 1, True),
        ("sample-novel", 1, False),
        ("sample-novel", 2, True),
    ]


def test_with_reversed_scene_ids_only_renames_scenes_so_ids_sort_against_start_order() -> None:
    normal = normal_book()
    book = with_reversed_scene_ids(normal)

    # 장면 ID만 바뀌고, 범위와 그 밖의 값, 챕터와 책 정보는 그대로다.
    assert replace(book, scenes=normal.scenes) == normal
    assert [
        replace(scene, external_id=original.external_id)
        for scene, original in zip(book.scenes, normal.scenes, strict=True)
    ] == list(normal.scenes)
    # 시작 문장의 순서로 놓은 ID가 사전 순서의 반대다.
    by_start = [
        scene.external_id for scene in sorted(book.scenes, key=lambda s: s.start_sentence_idx)
    ]
    assert by_start == ["z-first", "m-middle", "a-last"]
    assert by_start == sorted(by_start, reverse=True)


@pytest.mark.integration
def test_store_book_stores_each_book_in_its_own_committed_transaction(clean_db: str) -> None:
    # 동기 테스트에서 부른다. 저장한 것이 다른 엔진에서 보여야 커밋한 것이고, 따로 저장한 책은
    # created_at이 서로 다르다.
    assert store_book(clean_db, old_book()) == 1
    assert store_book(clean_db, another_book()) == 1
    assert store_book(clean_db, normal_book()) == 2

    async def read_books() -> list[Any]:
        engine = create_engine(clean_db)
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text("SELECT id, title, created_at FROM books ORDER BY created_at")
                )
                return list(rows.all())
        finally:
            await engine.dispose()

    books = asyncio.run(read_books())
    assert [(row.id, row.title) for row in books] == [
        ("sample-novel", "견본 소설"),
        ("another-book", "등대지기"),
    ]
    assert books[0].created_at < books[1].created_at


def test_books_loaded_together_are_saved_out_of_order_and_listed_in_code_point_order() -> None:
    saved_orders: list[tuple[str, ...]] = []
    for case in BOOKS_LOADED_TOGETHER:
        saved_ids, expected_ids = case.values
        assert isinstance(saved_ids, tuple) and isinstance(expected_ids, list)
        saved = tuple(str(book_id) for book_id in cast(tuple[object, ...], saved_ids))
        # 저장한 순서가 기대하는 순서가 아니고, 기대하는 순서는 글자의 코드 포인트 순서다.
        assert list(saved) != expected_ids, case.id
        assert expected_ids == sorted(saved), case.id
        saved_orders.append(saved)
    # 로캘의 순서(문장 부호를 건너뜀)와 코드 포인트 순서가 다른 경우가 있다.
    assert ("ab", "a-c") in saved_orders


def test_inexact_labels_are_not_float32_exact_and_need_one_to_eight_digits() -> None:
    def as_float32(value: float) -> float:
        (rounded,) = struct.unpack("f", struct.pack("f", value))
        return rounded

    values = [value for pair in INEXACT_LABELS for value in pair]
    digits = {len(Decimal(repr(abs(value))).normalize().as_tuple().digits) for value in values}

    assert all(-1 <= value <= 1 for value in values)
    # REAL을 64비트로 넓힌 값을 그대로 내면 다른 값이 된다.
    assert all(as_float32(value) != value for value in values)
    # 3자리 이하만 있으면 자릿수를 줄여 반올림하는 구현도 같은 값을 낸다. 4자리부터 8자리까지 둔다.
    assert {1, 4, 7, 8} <= digits
    assert max(digits) <= 8
