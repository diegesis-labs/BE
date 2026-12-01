"""모든 기능의 모델이 물려받는 공통 Base와, 여러 기능이 함께 가리키는 테이블의 선언. 선언만 둔다.

테이블의 이름, 컬럼, 제약은 docs/ARCHITECTURE.md 6절에 있다. 기능의 모델은 그 기능 폴더의
models.py에 두고, migrations/env.py가 그 모듈을 import해야 테이블이 Base.metadata에 실린다.
여러 기능 폴더가 함께 가리키는 테이블은 여기에 둔다. 기능 폴더 사이에 의존이 생기지 않게 하기
위해서다(docs/ADR.md의 ADR-048).
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Identity, Integer, MetaData, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# 제약과 인덱스의 이름을 정하는 규칙. 모델과 마이그레이션이 같은 이름을 쓰게 하고, 제약 위반의
# 원인을 이름으로 가려낼 수 있게 한다. CHECK 제약은 이름을 반드시 붙여야 한다.
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class EmbeddingModelModel(Base):
    """백엔드가 받는 임베딩 모델의 허용 목록. SQL로만 넣고 고친다(docs/ADR.md의 ADR-043).

    장면의 벡터(책), 구간의 벡터(음악), 사용자의 선곡 설정이 모두 이 테이블을 가리킨다.
    """

    __tablename__ = "embedding_models"
    # pgvector의 vector는 16000차원까지 담는다(ADR-050). 그보다 큰 차원의 모델은 등록하지 않는다.
    __table_args__ = (CheckConstraint("dim BETWEEN 1 AND 16000", name="dim_range"),)

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    dim: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
