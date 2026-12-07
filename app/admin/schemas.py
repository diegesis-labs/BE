"""묶음 적재의 응답 형식(docs/API.md 4.9절).

- 응답은 묶음의 종류에 따라 두 모양 가운데 하나다. 책 묶음은 BookBundleLoadResponse, 음악 묶음은
  MusicBundleLoadResponse이며, BundleLoadResponse는 둘의 합을 bundle_type으로 가른다. 그래서 음악
  묶음의 응답에는 book이라는 키가 없고 책 묶음의 응답에는 music이라는 키가 없다. 없는 쪽을 null로
  담지 않는다. OpenAPI 문서에도 두 모양이 bundle_type으로 갈리는 합(oneOf와 discriminator)으로
  실린다. 프론트엔드가 문서에서 타입을 만들기 때문이다(API.md 1절).
- 이름은 다른 폴더의 응답 형식과 겹치지 않게 짓는다. 겹치면 FastAPI가 OpenAPI 문서의 타입 이름에
  모듈 경로(app__...)를 붙인다.
- ignored_fields와 normalized_embeddings는 없을 때 빈 목록이며, 응답에서 필드를 빼지 않는다. 그래서
  기본값을 두지 않고 언제나 채워서 만든다.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class LoadedBook(BaseModel):
    """적재한 책의 ID와, 이번 적재로 만들어진 버전의 번호."""

    id: str
    version_no: int


class LoadedTrackItem(BaseModel):
    """이번에 적재한 곡의 ID와, 이번 적재로 만들어진 버전의 번호. 처음 적재한 곡은 1이다."""

    id: str
    version_no: int


class LoadedMusic(BaseModel):
    """음악 묶음 적재의 요약.

    - track_count는 묶음에 들어 있어서 새 버전이 만들어진 곡의 수이고, new_track_count는 그 가운데
      처음 적재한 곡의 수다. segment_count는 이번에 저장한 구간의 수다.
    - tracks는 곡 ID의 오름차순이며 길이가 track_count와 같다. 구간이 없는 곡도 담는다.
    """

    track_count: int
    new_track_count: int
    segment_count: int
    tracks: list[LoadedTrackItem]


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


class BookBundleLoadResponse(BaseModel):
    """POST /api/admin/bundles의 200 응답 가운데 책 묶음의 것."""

    bundle_type: Literal["book"]
    book: LoadedBook
    ignored_fields: list[IgnoredFieldItem]
    normalized_embeddings: list[NormalizedEmbeddingsItem]


class MusicBundleLoadResponse(BaseModel):
    """POST /api/admin/bundles의 200 응답 가운데 음악 묶음의 것."""

    bundle_type: Literal["music"]
    music: LoadedMusic
    ignored_fields: list[IgnoredFieldItem]
    normalized_embeddings: list[NormalizedEmbeddingsItem]


# POST /api/admin/bundles의 200 응답. 묶음의 종류(bundle_type)로 두 모양 가운데 하나가 된다.
BundleLoadResponse = Annotated[
    BookBundleLoadResponse | MusicBundleLoadResponse, Field(discriminator="bundle_type")
]
