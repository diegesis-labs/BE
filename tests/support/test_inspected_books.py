"""관리자용 조회의 가짜가 답할 값(tests/support/inspected_books.py)이 지키는 약속.

service와 경로의 테스트는 이 값으로 "다른 번호의 것을 돌려주면 실패한다"와 "본문과 캡션이 로그에
없다"를 확인한다. 값이 번호마다 다르지 않거나 본문과 캡션을 담지 않으면 그 테스트들이 틀린 구현에도
초록이 된다. 그래서 그 전제를 여기서 본다.
"""

from collections.abc import Mapping, Sequence
from typing import cast

from tests.support.inspected_books import (
    CAPTION,
    FIRST_SENTENCE,
    another_book,
    another_version,
    full_inspector,
    sample_book,
    sample_chapter,
    sample_version,
)


def sentence_texts(paragraphs: Sequence[Mapping[str, object]]) -> list[str]:
    return [
        cast(Mapping[str, str], sentence)["text"]
        for paragraph in paragraphs
        for sentence in cast(Sequence[object], paragraph["sentences"])
    ]


def test_books_have_exactly_one_current_version_and_differ_from_each_other() -> None:
    for book in (sample_book(), another_book()):
        assert [version.is_current for version in book.versions].count(True) == 1, book.id
    assert sample_book() != another_book()
    assert another_book().author is None
    # 목록의 순서(sample-novel, another-book)가 id의 순서와도 created_at의 순서와도 다르다.
    assert sample_book().id > another_book().id
    assert sample_book().created_at > another_book().created_at


def test_sample_versions_differ_by_number_in_every_count() -> None:
    first, second = sample_version(1), sample_version(2)

    assert (first.version_no, second.version_no) == (1, 2)
    assert (first.is_current, second.is_current) == (False, True)
    assert first.chapter_count != second.chapter_count
    assert first.scene_count != second.scene_count
    assert first.created_at != second.created_at
    assert first.chapters != second.chapters[: len(first.chapters)]
    assert another_version().book_id == "another-book"


def test_sample_chapters_differ_by_both_numbers() -> None:
    """버전 번호와 챕터 번호를 바꿔 넘기면((2, 3)과 (3, 2)) 다른 챕터가 나와야 한다."""
    chapters = [
        sample_chapter(2, 3),
        sample_chapter(3, 2),
        sample_chapter(2, 1),
        sample_chapter(1, 1),
    ]

    assert len({chapter.title for chapter in chapters}) == len(chapters)
    assert len({chapter.first_sentence_idx for chapter in chapters}) == len(chapters)
    assert [(chapter.version_no, chapter.chapter_no) for chapter in chapters] == [
        (2, 3),
        (3, 2),
        (2, 1),
        (1, 1),
    ]


def test_sample_chapter_carries_the_text_and_caption_the_log_checks_look_for() -> None:
    chapter = sample_chapter(2, 1)

    assert FIRST_SENTENCE in sentence_texts(chapter.paragraphs)
    assert CAPTION in [scene.caption for scene in chapter.scenes]


def test_full_inspector_holds_the_books_versions_and_chapters_it_promises() -> None:
    inspector = full_inspector()

    assert inspector.books == (sample_book(), another_book())
    assert {(version.book_id, version.version_no) for version in inspector.versions} == {
        ("sample-novel", 1),
        ("sample-novel", 2),
        ("another-book", 1),
    }
    assert [
        (chapter.book_id, chapter.version_no, chapter.chapter_no) for chapter in inspector.chapters
    ] == [
        ("sample-novel", 2, 3),
        ("sample-novel", 3, 2),
        ("sample-novel", 2, 1),
        ("sample-novel", 1, 1),
    ]
    assert inspector.calls == []
