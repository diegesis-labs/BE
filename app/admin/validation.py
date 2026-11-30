"""읽은 책 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 5절, ADR-044, ADR-045, ADR-048)."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.ports import BookToStore, BundleError, EmbeddingModelInfo, ReadBundle


@dataclass(frozen=True)
class IgnoredField:
    """규격에 없어서 읽지 않은 필드 하나."""

    file: str
    field: str


@dataclass(frozen=True)
class NormalizedEmbeddings:
    """길이가 1이 아니어서 정규화한 벡터가 있는 파일 하나와 그 수."""

    file: str
    count: int


@dataclass(frozen=True)
class BookValidation:
    """검증의 결과."""

    book: BookToStore | None
    errors: tuple[BundleError, ...]
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]


def validate_book_bundle(
    bundle: ReadBundle,
    *,
    registered_models: Sequence[EmbeddingModelInfo],
    accepted_schema_version_no: int,
) -> BookValidation:
    raise NotImplementedError
