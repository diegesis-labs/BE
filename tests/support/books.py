"""독자용과 관리자용 책 조회의 테스트가 함께 쓰는 도우미.

- FakeBookReader: BookReader 포트(app/core/ports.py)의 가짜. 넘겨받은 값으로 답하고, 불린 내용을
  기록한다.
- FakeBookInspector: BookInspector 포트(app/core/ports.py)의 가짜. 넘겨받은 값으로 답하고, 불린
  내용을 기록한다.
- normal_book(), old_book(), another_book(): docs/backlog/epic-4/testcase.md 머리의 "정상 책",
  "옛 책", "다른 책"을 저장할 수 있는 BookToStore로 만든다. 부를 때마다 새 객체를 돌려준다.
- sized_book(): 챕터와 장면의 수를 정해 만든 책. 질의의 수가 책의 크기에 따라 늘지 않는지 볼 때
  쓴다(TC-4.2.8, TC-4.4.10).
- with_reversed_scene_ids(): 장면 ID의 사전 순서가 시작 문장의 순서와 반대가 되게 바꾼 책. 장면을
  ID 순으로 내는 구현을 가려낸다(TC-4.4.5, TC-4.5.7).
- BOOKS_LOADED_TOGETHER: 한 트랜잭션에서 저장해 created_at이 같은 책들의 ID와 목록에 나올 순서.
  독자용과 관리자용 목록이 같은 순서인지 본다(TC-4.2.3, TC-4.4.1, ADR-054).
- INEXACT_LABELS: 32비트 실수로 정확히 나타나지 않는 평가 라벨 값. 라벨을 묶음에 적은 값으로
  돌려주는지 본다(TC-4.4.7, TC-4.5.8).
- save_and_commit(): 새 세션에서 책을 BooksRepository.save_book_version으로 저장하고 커밋한다.
- store_book(): save_and_commit을 앱과 다른 엔진으로 부른다. TestClient로 경로를 부르는 동기
  테스트가 쓴다.

독자용과 관리자용 조회의 service, 경로, repository의 테스트가 이 도우미를 쓴다. 도우미가 지키는
약속은 tests/support/test_books.py가 본다.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.core.database import create_engine, create_session_factory
from app.core.ports import (
    BookListEntry,
    BookOutline,
    BookToStore,
    ChapterBody,
    ChapterToStore,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedVersion,
    MentionedTrack,
    SceneToStore,
)
from tests.support.bundles import unit_vector


class FakeBookReader:
    """BookReader의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다.

    - books: get_book과 list_books가 답하는 책. list_books는 이 순서대로 BookListEntry를 만들어
      돌려주며, chapter_count는 그 책의 chapters의 길이다.
    - chapters: get_chapter가 답하는 챕터. book_id와 chapter_no가 모두 같은 것을 돌려준다.
    - calls: 불린 메서드와 받은 인자를 부른 순서대로 남긴다. 예: ("list_books",),
      ("get_book", "sample-novel"), ("get_chapter", "sample-novel", 1). "불리지 않았다"는
      calls == []로 확인한다.

    get_book과 get_chapter는 넘겨받은 객체를 그대로 돌려준다. 그래서 테스트는 돌려받은 값이 가짜가
    돌려준 바로 그 값인지를 `is`로 볼 수 있다. 없으면 None이다.
    """

    def __init__(
        self,
        books: Sequence[BookOutline] = (),
        chapters: Sequence[ChapterBody] = (),
    ) -> None:
        self.books: tuple[BookOutline, ...] = tuple(books)
        self.chapters: tuple[ChapterBody, ...] = tuple(chapters)
        self.calls: list[tuple[object, ...]] = []

    async def list_books(self) -> list[BookListEntry]:
        self.calls.append(("list_books",))
        return [
            BookListEntry(
                id=book.id,
                title=book.title,
                author=book.author,
                language=book.language,
                chapter_count=len(book.chapters),
            )
            for book in self.books
        ]

    async def get_book(self, book_id: str) -> BookOutline | None:
        self.calls.append(("get_book", book_id))
        return next((book for book in self.books if book.id == book_id), None)

    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None:
        self.calls.append(("get_chapter", book_id, chapter_no))
        return next(
            (
                chapter
                for chapter in self.chapters
                if chapter.book_id == book_id and chapter.chapter_no == chapter_no
            ),
            None,
        )


class FakeBookInspector:
    """BookInspector의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다.

    - books: inspect_book과 inspect_books가 답하는 책. inspect_books는 이 순서대로
      InspectedBookEntry를 만들어 돌려준다. current_version_no는 그 책의 versions 가운데
      is_current인 버전의 번호이고, version_count는 versions의 길이다. is_current인 버전이 하나가
      아니면 그 책으로 항목을 만들 수 없으므로 ValueError를 올린다.
    - versions: inspect_version이 답하는 버전 요약. book_id와 version_no가 모두 같은 것을 돌려준다.
    - chapters: inspect_chapter가 답하는 챕터. book_id, version_no, chapter_no가 모두 같은 것을
      돌려준다.
    - calls: 불린 메서드와 받은 인자를 부른 순서대로 남긴다. 예: ("inspect_books",),
      ("inspect_book", "sample-novel"), ("inspect_version", "sample-novel", 1),
      ("inspect_chapter", "sample-novel", 2, 3). "불리지 않았다"는 calls == []로 확인한다.

    inspect_book, inspect_version, inspect_chapter는 넘겨받은 객체를 그대로 돌려준다. 그래서
    테스트는 돌려받은 값이 가짜가 돌려준 바로 그 값인지를 `is`로 볼 수 있다. 없으면 None이다. 책,
    버전, 챕터는 따로 넘겨받으며 서로에게서 만들어 내지 않는다.
    """

    def __init__(
        self,
        books: Sequence[InspectedBook] = (),
        versions: Sequence[InspectedVersion] = (),
        chapters: Sequence[InspectedChapter] = (),
    ) -> None:
        self.books: tuple[InspectedBook, ...] = tuple(books)
        self.versions: tuple[InspectedVersion, ...] = tuple(versions)
        self.chapters: tuple[InspectedChapter, ...] = tuple(chapters)
        self.calls: list[tuple[object, ...]] = []

    async def inspect_books(self) -> list[InspectedBookEntry]:
        self.calls.append(("inspect_books",))
        return [_inspected_entry(book) for book in self.books]

    async def inspect_book(self, book_id: str) -> InspectedBook | None:
        self.calls.append(("inspect_book", book_id))
        return next((book for book in self.books if book.id == book_id), None)

    async def inspect_version(self, book_id: str, version_no: int) -> InspectedVersion | None:
        self.calls.append(("inspect_version", book_id, version_no))
        return next(
            (
                version
                for version in self.versions
                if version.book_id == book_id and version.version_no == version_no
            ),
            None,
        )

    async def inspect_chapter(
        self, book_id: str, version_no: int, chapter_no: int
    ) -> InspectedChapter | None:
        self.calls.append(("inspect_chapter", book_id, version_no, chapter_no))
        return next(
            (
                chapter
                for chapter in self.chapters
                if chapter.book_id == book_id
                and chapter.version_no == version_no
                and chapter.chapter_no == chapter_no
            ),
            None,
        )


def _inspected_entry(book: InspectedBook) -> InspectedBookEntry:
    """책 한 권의 목록 항목. is_current인 버전이 하나가 아니면 ValueError를 올린다."""
    current = [version.version_no for version in book.versions if version.is_current]
    if len(current) != 1:
        raise ValueError(f"{book.id}에 is_current인 버전이 {len(current)}개다. 하나여야 한다.")
    return InspectedBookEntry(
        id=book.id,
        title=book.title,
        author=book.author,
        language=book.language,
        current_version_no=current[0],
        version_count=len(book.versions),
        created_at=book.created_at,
        updated_at=book.updated_at,
    )


# --- 저장할 책 (docs/backlog/epic-4/testcase.md 머리) ---------------------------------------

# 정상 책의 문장. (idx, 문단의 시작인가, 본문). 문단은 idx 0, 3, 6, 8, 10에서 시작한다.
_NORMAL_SENTENCES: tuple[tuple[int, bool, str], ...] = (
    (0, True, "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다."),
    (1, False, "나는 이마를 유리창에 기댄 채 한동안 아무 생각도 하지 않았다."),
    (2, False, "옆자리의 라디오에서 오래된 노래가 작게 흘러나오기 시작했다."),
    (3, True, "다음 역을 알리는 방송이 노래를 잠시 덮었다."),
    (4, False, "맞은편의 아이가 창에 입김을 불어 작은 집을 그렸다."),
    (5, False, "아이의 어머니는 그 그림을 지우지 않고 바라만 보았다."),
    (6, True, "해가 지자 객차의 불빛이 유리창에 우리 얼굴을 비추었다."),
    (7, False, "누군가 짐칸에서 가방을 내리는 소리가 길게 울렸다."),
    (8, True, "종착역이 가까워질수록 사람들은 말이 없어졌다."),
    (9, False, "나는 내릴 준비를 하며 마지막으로 창밖을 보았다."),
    (10, True, "플랫폼에는 아무도 마중 나와 있지 않았다."),
    (11, False, "나는 가방을 고쳐 메고 천천히 계단을 올랐다."),
)

# 옛 책의 문장. 문장의 수와 문단의 나뉨은 정상 책의 문장 0~9와 같고, 본문은 모두 다르다.
_OLD_SENTENCES: tuple[tuple[int, bool, str], ...] = (
    (0, True, "버스가 정류장을 떠나자 먼지가 길게 일었다."),
    (1, False, "나는 창가 자리에 앉아 손에 쥔 표를 내려다보았다."),
    (2, False, "운전석의 라디오가 일기 예보를 웅얼거렸다."),
    (3, True, "비가 올 거라는 말에 누군가 한숨을 쉬었다."),
    (4, False, "뒷자리의 노인이 우산을 무릎 위에 올려놓았다."),
    (5, False, "창밖의 논은 벌써 누렇게 익어 가고 있었다."),
    (6, True, "고개를 넘자 바다가 잠깐 보였다가 사라졌다."),
    (7, False, "나는 그 짧은 푸른빛을 오래 떠올렸다."),
    (8, True, "읍내에 들어서자 버스는 속도를 줄였다."),
    (9, False, "나는 벨을 누르고 자리에서 일어났다."),
)

# 다른 책의 문장. 챕터 하나에 문단 하나다.
_ANOTHER_SENTENCES: tuple[tuple[int, bool, str], ...] = (
    (0, True, "등대지기는 매일 저녁 같은 시각에 불을 켰다."),
    (1, False, "그날 밤에는 바다에 배가 한 척도 없었다."),
)

_BOTH_MODELS = ("test-random", "muq-mulan")


def _chapter(
    sentences: Sequence[tuple[int, bool, str]], chapter_no: int, title: str, first: int, last: int
) -> ChapterToStore:
    """문장 first~last로 만든 챕터. 문단은 문단의 시작 표시에서 나뉘고 챕터마다 0부터 센다."""
    paragraphs: list[dict[str, Any]] = []
    for idx, starts, text in sentences[first : last + 1]:
        if starts or not paragraphs:
            paragraphs.append({"paragraph_idx": len(paragraphs), "sentences": []})
        paragraphs[-1]["sentences"].append({"idx": idx, "text": text})
    return ChapterToStore(
        chapter_no=chapter_no,
        title=title,
        first_sentence_idx=first,
        last_sentence_idx=last,
        content={"paragraphs": paragraphs},
    )


def _vectors(models: Sequence[str], seed: int) -> dict[str, list[float]]:
    """모델마다 다른 512차원 벡터. 넣는 순서는 models의 순서다."""
    return {model: unit_vector(512, seed=seed + model_no) for model_no, model in enumerate(models)}


def normal_book() -> BookToStore:
    """testcase.md 머리의 "정상 책". 부를 때마다 새 객체다.

    - 챕터는 (1, 제1장, 0~5), (2, 제2장, 6~9), (3, 제3장, 10~11)이고, 문단은 1챕터가 0~2와 3~5,
      2챕터가 6~7과 8~9, 3챕터가 10~11 하나다. 문장은 12개다.
    - 장면은 s1(0~2), s2(4~7), s3(8~9)다. s1은 평가 라벨을 모두 담고 언급된 곡이 없다. s2는 평가
      라벨이 없고 언급된 곡이 둘이다(둘째 곡은 아티스트가 없다). s3은 둘 다 없다. 캡션은 장면마다
      다른 영어 문장이다.
    - 벡터는 장면마다 test-random과 muq-mulan(512)이 하나씩이며, test-random을 먼저 넣는다. 값은
      장면과 모델마다 다르다.
    """
    return BookToStore(
        id="sample-novel",
        title="견본 소설",
        author="견본 작가",
        language="ko",
        chapters=(
            _chapter(_NORMAL_SENTENCES, 1, "제1장", 0, 5),
            _chapter(_NORMAL_SENTENCES, 2, "제2장", 6, 9),
            _chapter(_NORMAL_SENTENCES, 3, "제3장", 10, 11),
        ),
        scenes=(
            SceneToStore(
                external_id="s1",
                start_sentence_idx=0,
                end_sentence_idx=2,
                caption="quiet, contemplative solo piano, slow and gentle",
                valence=0.25,
                arousal=-0.5,
                tags=("calm", "nostalgic"),
                gems=("nostalgia",),
                mentioned_tracks=(),
                embeddings=_vectors(_BOTH_MODELS, seed=4100),
            ),
            SceneToStore(
                external_id="s2",
                start_sentence_idx=4,
                end_sentence_idx=7,
                caption="gentle 1960s acoustic folk rock, wistful and nostalgic",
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
                embeddings=_vectors(_BOTH_MODELS, seed=4110),
            ),
            SceneToStore(
                external_id="s3",
                start_sentence_idx=8,
                end_sentence_idx=9,
                caption="tense, dark ambient strings, slow build, uneasy",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(),
                embeddings=_vectors(_BOTH_MODELS, seed=4120),
            ),
        ),
    )


def old_book() -> BookToStore:
    """testcase.md 머리의 "옛 책". 정상 책과 같은 id로 정상 책보다 먼저 저장한다.

    제목이 `견본 소설 초고`이고 저자가 없다. 챕터는 (1, 첫 장, 0~5)와 (2, 둘째 장, 6~9)이고 문장의
    본문은 정상 책과 모두 다르다. 장면은 old1(0~1) 하나이며 벡터는 muq-mulan 하나뿐이다.
    """
    return BookToStore(
        id="sample-novel",
        title="견본 소설 초고",
        author=None,
        language="ko",
        chapters=(
            _chapter(_OLD_SENTENCES, 1, "첫 장", 0, 5),
            _chapter(_OLD_SENTENCES, 2, "둘째 장", 6, 9),
        ),
        scenes=(
            SceneToStore(
                external_id="old1",
                start_sentence_idx=0,
                end_sentence_idx=1,
                caption="dusty country road, plain acoustic guitar, unhurried",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(),
                embeddings=_vectors(("muq-mulan",), seed=4200),
            ),
        ),
    )


def another_book() -> BookToStore:
    """testcase.md 머리의 "다른 책". id가 another-book이고 저자가 없다.

    챕터 하나(1, 제1장, 0~1)와 장면 하나(a1, 0~1)를 가진다. 벡터는 정상 책처럼 test-random과
    muq-mulan이 하나씩이다.
    """
    return BookToStore(
        id="another-book",
        title="등대지기",
        author=None,
        language="ko",
        chapters=(_chapter(_ANOTHER_SENTENCES, 1, "제1장", 0, 1),),
        scenes=(
            SceneToStore(
                external_id="a1",
                start_sentence_idx=0,
                end_sentence_idx=1,
                caption="lonely sea at night, slow ambient drone, distant",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(),
                embeddings=_vectors(_BOTH_MODELS, seed=4300),
            ),
        ),
    )


def sized_book(book_id: str, *, chapter_count: int, scene_count: int) -> BookToStore:
    """챕터 chapter_count개와 장면 scene_count개를 가진 책.

    - 챕터마다 문장이 같은 수(scene_count를 챕터 수로 나눠 올림한 값, 적어도 2)이고 문단은 하나다.
      문장의 본문은 모두 다르다.
    - 장면 n(external_id `z<n>`)은 문장 n 하나를 덮는다. 그래서 장면은 앞의 챕터부터 채워진다.
    - 벡터는 장면마다 test-random과 muq-mulan(512)이 하나씩이다.
    """
    per_chapter = max(2, -(-scene_count // chapter_count))
    sentences = tuple(
        (idx, idx % per_chapter == 0, f"{book_id}의 {idx}번째 문장이다.")
        for idx in range(chapter_count * per_chapter)
    )
    return BookToStore(
        id=book_id,
        title=f"{book_id}의 제목",
        author=None,
        language="ko",
        chapters=tuple(
            _chapter(
                sentences,
                no,
                f"제{no}장",
                (no - 1) * per_chapter,
                no * per_chapter - 1,
            )
            for no in range(1, chapter_count + 1)
        ),
        scenes=tuple(
            SceneToStore(
                external_id=f"z{n}",
                start_sentence_idx=n,
                end_sentence_idx=n,
                caption=f"placeholder caption number {n}",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(),
                embeddings=_vectors(_BOTH_MODELS, seed=50000 + 10 * n),
            )
            for n in range(scene_count)
        ),
    )


# with_reversed_scene_ids가 정상 책의 장면 ID를 바꿀 이름. 사전 순서(a < m < z)가 시작 문장의
# 순서(s1 < s2 < s3)와 반대다. 정상 책의 s1, s2, s3은 두 순서가 같아서, 장면을 ID 순으로 내는 구현도
# 초록이 된다.
REVERSED_SCENE_IDS = {"s1": "z-first", "s2": "m-middle", "s3": "a-last"}


def with_reversed_scene_ids(book: BookToStore) -> BookToStore:
    """장면 ID를 REVERSED_SCENE_IDS로 바꾼 책. 범위와 그 밖의 값은 그대로다."""
    return replace(
        book,
        scenes=tuple(
            replace(scene, external_id=REVERSED_SCENE_IDS[scene.external_id])
            for scene in book.scenes
        ),
    )


# 한 트랜잭션에서 이 순서로 저장한 책들의 ID와, 목록에 나올 ID의 순서. 저장한 순서는 기대하는
# 순서와 다르므로, 순서를 정하지 않아 넣은 순서대로 나와도 드러난다.
BOOKS_LOADED_TOGETHER = [
    pytest.param(("b-book", "a-book"), ["a-book", "b-book"], id="a-book-b-book"),
    # ID의 순서는 글자의 코드 포인트 순서다(`-`가 영소문자보다 앞). 데이터베이스의 로캘에 따라
    # 문장 부호를 건너뛰고 비교하면 `ab`가 먼저 나온다. 운영과 테스트의 로캘이 달라도 순서는
    # 같아야 한다.
    pytest.param(("ab", "a-c"), ["a-c", "ab"], id="code-point-order"),
    # 두 권으로는 순서를 정하지 않은 구현이 우연히 맞을 수 있다(집계의 해시 순서 등). 여러 권을
    # 섞인 순서로 저장해 우연히 맞을 가능성을 없앤다.
    pytest.param(
        ("d-book", "b-book", "f-book", "a-book", "e-book", "c-book"),
        ["a-book", "b-book", "c-book", "d-book", "e-book", "f-book"],
        id="six-books",
    ),
]

# 32비트 실수(REAL)로 정확히 나타나지 않는 평가 라벨 값의 (valence, arousal). 예시 묶음
# (scripts/make_sample_bundles.py)과 docs/AI_CONTRACT.md 4.3절의 예가 이런 값을 쓴다. 정상 책의
# 0.25와 -0.5는 32비트 실수로 정확하므로, REAL을 64비트로 넓힌 값을 그대로 내도 같아 보인다. 유효
# 숫자가 3자리 이하인 값만 쓰면 소수 셋째 자리나 유효 숫자 6자리, 7자리로 반올림하는 구현도 같은
# 값을 내므로, 32비트 실수가 담는 자릿수 안에서 4자리부터 8자리까지의 값도 둔다.
INEXACT_LABELS = [
    (-0.6, -0.35),
    (0.4, 0.7),
    (-0.2, 0.1),
    (0.333, -0.999),
    (0.1234, 0.1234567),
    (0.12345679, 0.99999994),
]


async def save_and_commit(
    session_factory: async_sessionmaker[AsyncSession], book: BookToStore
) -> int:
    """새 세션에서 책을 저장하고 커밋한 뒤 그 version_no를 돌려준다.

    저장(BooksRepository.save_book_version)은 커밋하지 않으므로 이 도우미가 커밋한다. 세션마다
    트랜잭션이 따로이므로, 따로 부른 두 책의 books.created_at은 서로 다르다.
    """
    async with session_factory() as session:
        version_no = await BooksRepository(session).save_book_version(book)
        await session.commit()
    return version_no


def store_book(url: str, book: BookToStore) -> int:
    """book을 앱과 다른 엔진의 새 세션에서 저장하고 커밋한 뒤 그 version_no를 돌려준다.

    부를 때마다 트랜잭션이 따로이므로, 따로 넣은 두 책의 books.created_at은 서로 다르다.
    """

    async def run() -> int:
        engine = create_engine(url)
        try:
            return await save_and_commit(create_session_factory(engine), book)
        finally:
            await engine.dispose()

    return asyncio.run(run())
