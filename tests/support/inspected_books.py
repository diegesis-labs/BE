"""관리자용 책 조회의 가짜 저장소(FakeBookInspector)가 답할 값.

관리자용 조회 service(tests/admin/test_books_service.py)와 경로(tests/admin/test_books_router.py)의
단위 테스트가 함께 쓴다. 데이터베이스에 저장한 책이 아니라 BookInspector 포트가 돌려줄 레코드를 바로
만든다. 데이터베이스를 거친 값은 tests/support/books.py의 책으로 만든다.

- 책은 sample-novel(버전 1과 2)과 another-book(버전 1)이다. 책 목록의 순서가 id의 순서와도
  created_at의 순서와도 다르다.
- 버전 요약과 챕터는 번호마다 값이 달라서, 다른 번호의 것을 돌려주면 ==가 실패한다.
- full_inspector()는 위 값을 모두 가진 가짜다.

이 값이 지키는 약속은 tests/support/test_inspected_books.py가 본다.
"""

from datetime import UTC, datetime

from app.core.ports import (
    InspectedBook,
    InspectedChapter,
    InspectedChapterOutline,
    InspectedEmbeddingModel,
    InspectedScene,
    InspectedVersion,
    InspectedVersionEntry,
    MentionedTrack,
)
from tests.support.books import FakeBookInspector

FIRST_SENTENCE = "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다."
CAPTION = "A slow, wistful piano piece with a gentle sense of motion"


def at(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, 14, 7, tzinfo=UTC)


def sample_book() -> InspectedBook:
    return InspectedBook(
        id="sample-novel",
        title="견본 소설",
        author="견본 작가",
        language="ko",
        created_at=at(30),
        updated_at=at(30, 5),
        versions=(
            InspectedVersionEntry(version_no=2, is_current=True, created_at=at(30, 5)),
            InspectedVersionEntry(version_no=1, is_current=False, created_at=at(30)),
        ),
    )


def another_book() -> InspectedBook:
    return InspectedBook(
        id="another-book",
        title="다른 책",
        author=None,
        language="ko",
        created_at=at(29),
        updated_at=at(29),
        versions=(InspectedVersionEntry(version_no=1, is_current=True, created_at=at(29)),),
    )


def sample_version(version_no: int) -> InspectedVersion:
    """sample-novel의 버전 요약. 버전마다 챕터와 수가 달라서, 다른 버전을 돌려주면 ==가 실패한다."""
    chapter_count = version_no + 1
    return InspectedVersion(
        book_id="sample-novel",
        version_no=version_no,
        is_current=version_no == 2,
        created_at=at(30, version_no),
        chapter_count=chapter_count,
        sentence_count=10 * chapter_count,
        scene_count=version_no,
        chapters=tuple(
            InspectedChapterOutline(
                chapter_no=no,
                title=f"버전 {version_no}의 제{no}장",
                first_sentence_idx=10 * (no - 1),
                last_sentence_idx=10 * no - 1,
                scene_count=no % 2,
            )
            for no in range(1, chapter_count + 1)
        ),
        embedding_models=(
            InspectedEmbeddingModel(name="muq-mulan", dim=512, scene_count=version_no),
        ),
    )


def another_version() -> InspectedVersion:
    return InspectedVersion(
        book_id="another-book",
        version_no=1,
        is_current=True,
        created_at=at(29),
        chapter_count=1,
        sentence_count=2,
        scene_count=1,
        chapters=(
            InspectedChapterOutline(
                chapter_no=1,
                title="제1장",
                first_sentence_idx=0,
                last_sentence_idx=1,
                scene_count=1,
            ),
        ),
        embedding_models=(),
    )


def sample_chapter(version_no: int, chapter_no: int) -> InspectedChapter:
    """sample-novel의 버전 version_no의 챕터 chapter_no. 번호마다 제목과 범위가 다르다."""
    first = 100 * version_no + 10 * (chapter_no - 1)
    return InspectedChapter(
        book_id="sample-novel",
        version_no=version_no,
        chapter_no=chapter_no,
        title=f"버전 {version_no}의 제{chapter_no}장",
        first_sentence_idx=first,
        last_sentence_idx=first + 2,
        paragraphs=[
            {
                "paragraph_idx": 0,
                "sentences": [
                    {"idx": first, "text": FIRST_SENTENCE},
                    {"idx": first + 1, "text": f"버전 {version_no}의 제{chapter_no}장."},
                ],
            },
            {"paragraph_idx": 1, "sentences": [{"idx": first + 2, "text": "새 문단의 문장."}]},
        ],
        scenes=(
            InspectedScene(
                external_id="s1",
                start_sentence_idx=first,
                end_sentence_idx=first + 1,
                caption=CAPTION,
                valence=0.25,
                arousal=-0.5,
                tags=("calm", "nostalgic"),
                gems=("nostalgia",),
                mentioned_tracks=(),
                embedding_models=("muq-mulan", "test-random"),
            ),
            InspectedScene(
                external_id="s2",
                start_sentence_idx=first + 1,
                end_sentence_idx=first + 20,
                caption="An old, warm radio ballad playing softly in the background",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(
                    MentionedTrack(
                        title="Norwegian Wood (This Bird Has Flown)", artist="The Beatles"
                    ),
                    MentionedTrack(title="Michelle", artist=None),
                ),
                embedding_models=("muq-mulan",),
            ),
        ),
    )


def full_inspector() -> FakeBookInspector:
    """sample-novel의 버전 1과 2, another-book의 버전 1을 가진 가짜.

    챕터는 sample-novel의 (버전 2, 챕터 3), (버전 3, 챕터 2), (버전 2, 챕터 1), (버전 1, 챕터 1)
    이다. (2, 3)과 (3, 2)가 함께 있으므로, 두 번호를 바꿔 넘기면 다른 챕터가 나온다.
    """
    return FakeBookInspector(
        books=[sample_book(), another_book()],
        versions=[sample_version(2), another_version(), sample_version(1)],
        chapters=[
            sample_chapter(2, 3),
            sample_chapter(3, 2),
            sample_chapter(2, 1),
            sample_chapter(1, 1),
        ],
    )
