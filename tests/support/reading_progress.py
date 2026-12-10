"""읽은 위치의 테스트가 함께 쓰는 도우미.

- FakeReadingProgressStore: ReadingProgressStore 포트(app/core/ports.py)의 가짜. 사용자와 책의
  쌍마다 값 하나를 쥐고, 불린 내용을 기록한다.
- BOOK_A, BOOK_B: docs/backlog/epic-6/testcase.md가 book_a, book_b라고 부르는 책의 ID.
- book_with_chapters(): 챕터마다 문장 범위를 정해 만든, 장면이 없는 책. 실제 데이터베이스의
  테스트가 책을 저장해 둘 때 쓴다.

읽은 위치의 저장소, service, 경로와 위치 알림의 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_reading_progress.py가 본다.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from app.core.ports import BookToStore, ReadingPosition
from tests.support.books import _chapter

# testcase.md의 book_a와 book_b. books.id의 CHECK(^[a-z0-9]+(-[a-z0-9]+)*$)가 밑줄을 받지 않으므로
# 케이스가 부르는 이름의 밑줄을 하이픈으로 바꾼 값을 책 ID로 쓴다.
BOOK_A = "book-a"
BOOK_B = "book-b"


class FakeReadingProgressStore:
    """ReadingProgressStore의 가짜. 사용자와 책의 쌍마다 값 하나를 쥐고, 불린 내용을 기록한다.

    - positions: (user_id, book_id)마다 저장된 읽은 위치. 생성자에 넘긴 사전을 복사해 쥔다. 그래서
      테스트가 넘긴 사전을 나중에 바꿔도 가짜의 값은 바뀌지 않는다.
    - calls: 불린 메서드와 받은 인자를 부른 순서대로 남긴다. 예: ("save_position", user_id,
      "book_a", ReadingPosition(1, 50)), ("get_position", user_id, "book_a"). "불리지 않았다"는
      calls == []로, "쓰는 기능이 불리지 않았다"는 calls에 "save_position"으로 시작하는 항목이 없는
      것으로 확인한다.
    """

    def __init__(self, positions: Mapping[tuple[UUID, str], ReadingPosition] | None = None) -> None:
        self.positions: dict[tuple[UUID, str], ReadingPosition] = dict(positions or {})
        self.calls: list[tuple[Any, ...]] = []

    async def save_position(self, user_id: UUID, book_id: str, position: ReadingPosition) -> None:
        self.calls.append(("save_position", user_id, book_id, position))
        self.positions[(user_id, book_id)] = position

    async def get_position(self, user_id: UUID, book_id: str) -> ReadingPosition | None:
        self.calls.append(("get_position", user_id, book_id))
        return self.positions.get((user_id, book_id))


def book_with_chapters(book_id: str, ranges: Sequence[tuple[int, int]]) -> BookToStore:
    """n번째 챕터(번호 n)가 ranges[n-1]의 문장 범위(첫 문장, 마지막 문장, 둘 다 포함)를 가진 책.

    - 챕터의 본문은 그 범위의 문장을 문단 하나에 담는다. 모양은 tests/support/books.py가 만드는
      챕터와 같다. 문장의 본문은 책과 인덱스마다 다르다.
    - 장면과 벡터는 없다. 읽은 위치의 테스트는 챕터의 범위만 쓴다.
    - 같은 ID로 다시 저장하면 저장소가 새 버전을 만든다. 그래서 [(0, 199)]를 먼저, [(0, 99),
      (100, 149)]를 다음에 저장하면 testcase.md의 book_a의 버전 1과 버전 2가 된다.
    """
    last = max((end for _, end in ranges), default=-1)
    sentences = tuple((idx, False, f"{book_id}의 {idx}번째 문장이다.") for idx in range(last + 1))
    return BookToStore(
        id=book_id,
        title=f"{book_id}의 제목",
        author=None,
        language="ko",
        chapters=tuple(
            _chapter(sentences, no, f"제{no}장", first, end)
            for no, (first, end) in enumerate(ranges, start=1)
        ),
        scenes=(),
    )
