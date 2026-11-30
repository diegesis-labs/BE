"""묶음 적재의 응답 형식(docs/API.md 4.9절).

ignored_fields와 normalized_embeddings는 없을 때 빈 목록이며, 응답에서 필드를 빼지 않는다. 그래서
기본값을 두지 않고 언제나 채워서 만든다.
"""

from typing import Literal

from pydantic import BaseModel


class LoadedBook(BaseModel):
    """적재한 책의 ID와, 이번 적재로 만들어진 버전의 번호."""

    id: str
    version_no: int


class IgnoredFieldItem(BaseModel):
    """규격에 없어서 읽지 않은 필드.

    field는 안쪽의 필드를 점으로 잇고, 목록의 항목에 든 필드는 인덱스 없이 적는다.
    """

    file: str
    field: str


class NormalizedEmbeddingsItem(BaseModel):
    """벡터 파일 하나에서 정규화한 뒤 저장한 벡터의 수. 정규화한 벡터가 없는 파일은 담지 않는다."""

    file: str
    count: int


class BundleLoadResponse(BaseModel):
    """POST /api/admin/bundles의 200 응답."""

    # 적재한 묶음의 종류다. 음악 묶음은 그것을 적재하는 Epic(E5) 전까지 받지 않으므로 "book"뿐이다.
    bundle_type: Literal["book"]
    book: LoadedBook
    ignored_fields: list[IgnoredFieldItem]
    normalized_embeddings: list[NormalizedEmbeddingsItem]
