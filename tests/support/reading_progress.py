"""읽은 위치의 테스트가 함께 쓰는 도우미.

- FakeReadingProgressStore: ReadingProgressStore 포트(app/core/ports.py)의 가짜. 사용자와 책의
  쌍마다 값 하나를 쥐고, 불린 내용을 기록한다.

읽은 위치의 service와 경로, 위치 알림의 테스트가 이 가짜를 쓴다. 가짜가 지키는 약속은
tests/support/test_reading_progress.py가 본다.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.core.ports import ReadingPosition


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
