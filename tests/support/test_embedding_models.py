"""`clean_db`가 `embedding_models`를 마이그레이션이 넣은 모델만 있는 상태로 두는지의 테스트.

`clean_db`는 `tests/conftest.py`의 `truncate_tables`로 테이블을 비운 뒤
`tests/support/embedding_models.py`의 `insert_seeded_embedding_models`로 모델을 다시 넣는다.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import truncate_tables
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS

pytestmark = pytest.mark.integration


async def model_rows(engine: AsyncEngine) -> list[tuple[str, int]]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT name, dim FROM embedding_models ORDER BY name")
        )
        return [(name, dim) for name, dim in rows]


def test_seeded_models_are_sorted_by_name_without_duplicates() -> None:
    names = [name for name, _ in SEEDED_EMBEDDING_MODELS]

    assert names == sorted(set(names))


async def test_clean_db_leaves_only_the_seeded_models(db_engine: AsyncEngine) -> None:
    assert await model_rows(db_engine) == list(SEEDED_EMBEDDING_MODELS)


async def test_truncate_tables_drops_added_models_and_restores_changed_ones(
    clean_db: str, db_engine: AsyncEngine
) -> None:
    """테스트가 모델을 더하고, 지우고, 고친 뒤에도, 비우고 나면 마이그레이션이 넣은 두 행만 남는다.

    `clean_db`가 테스트를 시작할 때 부르는 것과 같은 함수로 비운다.
    """
    async with db_engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO embedding_models (name, dim) VALUES ('extra-model', 4)")
        )
        await connection.execute(text("DELETE FROM embedding_models WHERE name = 'test-random'"))
        await connection.execute(
            text("UPDATE embedding_models SET dim = 256 WHERE name = 'muq-mulan'")
        )
    assert await model_rows(db_engine) == [("extra-model", 4), ("muq-mulan", 256)]

    await truncate_tables(clean_db)

    assert await model_rows(db_engine) == list(SEEDED_EMBEDDING_MODELS)
