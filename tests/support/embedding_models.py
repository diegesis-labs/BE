"""마이그레이션이 `embedding_models`에 넣는 임베딩 모델(docs/ADR.md의 ADR-043).

통합 테스트는 이 값을 두 곳에서 쓴다.

- `tests/conftest.py`의 `clean_db`는 테이블을 비운 뒤 이 모델들만 다시 넣는다. 테스트가 넣은 모델은
  없어지고, 테스트가 지운 모델은 돌아온다.
- `tests/books/test_models.py`의 TC-3.1.1은 `clean_db`를 거치지 않은 새 데이터베이스에서
  마이그레이션의 결과를 이 값과 견준다. 그래서 마이그레이션이 모델을 넣지 않으면 `clean_db`가 넣어
  주더라도 드러난다.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# (이름, 차원). 이름의 순서로 둔다.
SEEDED_EMBEDDING_MODELS: tuple[tuple[str, int], ...] = (
    ("muq-mulan", 512),
    ("test-random", 512),
)


async def insert_seeded_embedding_models(connection: AsyncConnection) -> None:
    """`SEEDED_EMBEDDING_MODELS`를 `embedding_models`에 넣는다. 그 테이블이 비어 있을 때 부른다."""
    await connection.execute(
        text("INSERT INTO embedding_models (name, dim) VALUES (:name, :dim)"),
        [{"name": name, "dim": dim} for name, dim in SEEDED_EMBEDDING_MODELS],
    )
