"""검증을 마친 곡들을 저장하고, 등록된 임베딩 모델과 적재된 곡을 읽고, 장면의 벡터와 가까운 구간을
찾는 repository.

스키마는 docs/ARCHITECTURE.md 6절의 음악 영역에, 저장의 순서는 docs/API.md 4.9절의 동작 순서(음악
묶음)에, 관리자용 읽기의 대상과 순서는 docs/API.md 4.12절에, 위치 알림용 검색의 약속은
app/core/ports.py의 VectorSearch와 docs/ARCHITECTURE.md 4절에 있다. 곡마다 버전으로 쌓는 이유는
docs/ADR.md의 ADR-060에, 벡터 검색을 이 저장소가 맡는 이유는 ADR-070에 있다. 이 모듈이 지키는 것은
다음과 같다.

- 커밋하지 않는다. 트랜잭션의 경계는 get_db_session(app/core/database.py)이 정한다. 묶음에 든 모든
  곡의 정보, 새 버전, 구간, 벡터가 한 트랜잭션이어야 저장 중에 문제가 생겼을 때 전부 되돌려진다
  (ADR-019).
- tracks의 행은 언제나 곡 ID의 오름차순으로 넣거나 갱신해서 잠그고, 잠근 뒤에 version_no를 읽는다.
  넘겨받은 순서로 잠그면 곡이 겹치는 두 묶음이 서로를 기다리며 멈추고, 잠그기 전에 읽으면 두 적재가
  같은 번호를 계산한다(ADR-060).
- 이미 있는 곡은 제목, 아티스트, 길이, 라이선스, 저작자 표기와 updated_at만 바꾼다. created_at,
  storage_key, is_excluded는 바꾸지 않는다. 검색에서 뺀 곡이 다시 올렸다는 이유로 되살아나면 안
  된다(D-62).
- 이전 버전의 행은 지우거나 고치지 않는다. 바꾸는 것은 is_current 하나다(ADR-060).
- 등록된 모델을 담아 두지 않는다. SQL로 넣거나 뺀 모델이 다음 적재부터 반영되어야 한다(ADR-043).
- 보내는 문장의 수는 곡과 구간의 수에 비례하지 않는다. 행마다 문장을 보내지 않고 여러 행을 한
  문장으로 넣으며, 한 문장에 담는 행은 _ROWS_PER_STATEMENT개까지다. 묶음 하나에 곡이 천 개, 구간이
  만 개를 넘을 수 있기 때문이다(E5 못 박을 것).
- 묶음의 규격을 검사하지 않는다. 그것은 검증 로직(app/admin/)의 일이고, 데이터베이스의 제약이
  마지막 방어선이다. 그 제약의 위반은 삼키지 않고 그대로 올린다.
- 관리자용 읽기는 SELECT만 보내고 행을 잠그지 않으며, 옛 버전까지 읽는다(ADR-063). 한 기능이 보내는
  문장의 수는 곡과 구간의 수와 상관없이 같다. 읽은 결과를 담아 두지 않는다.
- 위치 알림용 검색(search_segments)은 SELECT 한 문장만 보내고 행을 잠그지 않으며, 곡마다 현재
  버전의 구간만 읽고 is_excluded인 곡을 뺀다(ADR-060, D-62). k와 구간의 수와 상관없이 한 문장이고,
  곡의 정보를 같은 문장으로 읽는다. 거리가 같은 구간의 순서는 묶음의 구간 ID가 아니라 데이터베이스의
  구간 ID(track_segments.id)의 순서다. 읽은 결과를 담아 두지 않는다.
- 벡터의 값(segment_embeddings.embedding)은 파이썬으로 읽지 않는다. 관리자용 읽기가 벡터에 관해
  읽는 것은 어느 구간에 어느 모델의 행이 있는지뿐이고(ADR-063), 검색은 거리의 계산, 정렬, 자르기를
  데이터베이스 안에서 하고 거리만 읽는다(ADR-002, ADR-019). 그래서 ORM 객체를 통째로 읽지 않고
  필요한 컬럼만 고른다.
- 곡 ID, 구간 ID, 모델 이름의 순서는 코드 포인트 순서(COLLATE "C")다. 데이터베이스의 로캘이 문장
  부호를 건너뛰고 비교하면 운영과 테스트의 순서가 달라지기 때문이다. 책 조회와 같다.
- 데이터베이스가 담을 수 없는 값(U+0000이나 짝이 없는 서로게이트가 든 문자열, 32비트를 넘는 버전
  번호와 모델 ID, 64비트를 넘는 건너뛸 수)은 문장을 보내기 전에 가려 "없음"이나 빈 쪽으로 다룬다.
  검색의 k는 32비트의 상한으로 좁혀 보낸다. 질의의 예외를 잡아 바꾸지 않는다. 실패한 문장은 그
  트랜잭션의 뒤 문장을 모두 실패시키기 때문이다(ADR-054).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import math
import re
import struct
import uuid
from collections.abc import Iterator, Sequence
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from typing import Any

from sqlalchemy import (
    ARRAY,
    BigInteger,
    BindParameter,
    ColumnElement,
    Select,
    Text,
    and_,
    any_,
    bindparam,
    func,
    insert,
    literal,
    null,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.database import DbSession
from app.core.models import EmbeddingModelModel
from app.core.ports import (
    EmbeddingModelInfo,
    InspectedSegment,
    InspectedSegmentModel,
    InspectedTrack,
    InspectedTrackEntry,
    InspectedTrackPage,
    InspectedTrackVersion,
    InspectedTrackVersionEntry,
    LoadedTrack,
    SavedTrackVersion,
    SegmentMatch,
    SegmentToStore,
    TrackSort,
    TrackToStore,
)
from app.music.models import (
    SegmentEmbeddingModel,
    TrackModel,
    TrackSegmentModel,
    TrackVersionModel,
)

# 한 문장에 넣는 행의 상한. 한 행의 매개변수는 많아야 9개(구간)이므로, 한 문장의 매개변수는
# asyncpg가 한 문장에 받는 상한(32767)보다 적다. 곡 200개에 구간 2,000개인 묶음도 문장 몇 개로
# 끝난다.
_ROWS_PER_STATEMENT = 1000

# 데이터베이스가 담을 수 없는 글자. U+0000은 text에 담기지 않고, 짝이 없는 서로게이트는 UTF-8로
# 나타낼 수 없다(docs/GLOSSARY.md). 묶음의 검증(app/admin/validation_common.py)이 거부하는 글자와
# 같다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# PostgreSQL의 integer(32비트)가 담는 범위. 버전의 번호는 이 타입의 컬럼이다.
_INTEGER_MIN = -(2**31)
_INTEGER_MAX = 2**31 - 1

# PostgreSQL의 bigint(64비트)가 담는 범위. 목록의 LIMIT과 OFFSET은 이 타입으로 보낸다.
_BIGINT_MIN = -(2**63)
_BIGINT_MAX = 2**63 - 1

# 32비트 실수를 십진 표기로 적었다가 다시 읽어도 언제나 같은 값이 되는 유효 숫자의 자릿수.
_REAL_ROUND_TRIP_DIGITS = 9

# 곡 ID, 구간 ID, 임베딩 모델의 이름을 비교하는 방식. 코드 포인트 순서다(COLLATE "C").
_TRACK_ID_ORDER = TrackModel.id.collate("C")
_SEGMENT_ID_ORDER = TrackSegmentModel.external_id.collate("C")
_MODEL_NAME_ORDER = EmbeddingModelModel.name.collate("C")

# 목록의 순서. "recent"는 마지막으로 적재한 시각이 늦은 곡부터이고, 시각이 같으면 곡 ID의 순서다.
# 끝에 언제나 곡 ID를 두므로 순서가 하나로 정해지고, 쪽을 넘겨도 곡이 빠지거나 두 번 나오지 않는다
# (docs/API.md 4.12절).
_TRACK_ORDERS: dict[TrackSort, tuple[ColumnElement[Any], ...]] = {
    "id": (_TRACK_ID_ORDER,),
    "recent": (TrackModel.updated_at.desc(), _TRACK_ID_ORDER),
}

# 목록의 곡마다 잇는 현재 버전(is_current). 곡마다 하나뿐이다(부분 유니크 인덱스).
_CURRENT_VERSION = aliased(TrackVersionModel, name="current_version")
_CURRENT_VERSION_OF_TRACK = and_(
    _CURRENT_VERSION.track_id == TrackModel.id, _CURRENT_VERSION.is_current.is_(True)
)


class MusicRepository:
    """MusicStore, TrackInspector, VectorSearch(app/core/ports.py)를 구조적으로 만족한다.

    곡이나 버전을 지우고 is_excluded를 바꾸고 임베딩 모델을 넣고 빼는 메서드는 두지 않는다. 그 일은
    SQL로만 한다(ADR-043, D-62). is_excluded인 곡을 빼고 읽는 것은 위치 알림용 검색
    (search_segments) 하나다. 관리자용 읽기는 is_excluded인 곡도 읽는다. 벡터 검색의 어댑터를 따로
    두지 않고 이 저장소가 구현한다(ADR-070).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        """등록된 임베딩 모델을 이름순으로 모두 돌려준다. 부를 때마다 테이블을 읽는다(ADR-043)."""
        rows = await self._session.execute(
            select(EmbeddingModelModel.name, EmbeddingModelModel.dim).order_by(
                EmbeddingModelModel.name
            )
        )
        return [EmbeddingModelInfo(name=row.name, dim=row.dim) for row in rows]

    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]:
        """ID가 track_ids에 있거나 음원 키가 storage_keys에 있는 곡을 질의 하나로 읽는다.

        두 목록을 각각 배열 매개변수 하나로 넘기므로, 목록이 길어도 문장은 하나다. 행을 잠그지
        않는다. 담을 수 없는 값을 거른 뒤 두 목록이 모두 비면 문장을 보내지 않는다.
        """
        ids = sorted({value for value in track_ids if _storable_text(value)})
        keys = sorted({value for value in storage_keys if _storable_text(value)})
        if not ids and not keys:
            return []
        rows = await self._session.execute(
            select(TrackModel.id, TrackModel.storage_key).where(
                or_(
                    TrackModel.id == any_(_text_array(ids)),
                    TrackModel.storage_key == any_(_text_array(keys)),
                )
            )
        )
        return [LoadedTrack(id=row.id, storage_key=row.storage_key) for row in rows]

    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]:
        """곡들을 곡마다 새 버전으로 저장하고, 곡 ID의 오름차순으로 새 버전을 돌려준다.

        순서는 docs/API.md 4.9절의 동작 순서와 같다. 커밋하지 않는다.

        1. tracks에 곡 ID의 오름차순으로 행을 넣거나 곡 정보를 갱신한다. 이 문장이 그 행들을 그
           순서로 트랜잭션이 끝날 때까지 잠그므로, 같은 곡을 저장하는 다른 트랜잭션은 여기에서
           기다린다(ADR-060). 이미 있는 곡의 storage_key가 넘겨받은 값과 다르면 RuntimeError를
           올린다(_upsert_and_lock_tracks).
        2. 곡마다 가장 큰 version_no를 읽는다. 잠근 뒤에 읽어야 번호가 겹치지 않는다. 버전이 없던
           곡이 처음 적재한 곡이다.
        3. 이전 현재 버전의 is_current를 내린다. 4번보다 먼저 해야 현재 버전이 하나라는 부분 유니크
           인덱스를 어기지 않는다.
        4. 곡마다 새 버전을 현재 버전으로 넣는다. 구간이 없는 곡도 새 버전을 만든다.
        5. 구간과 구간의 벡터를 넣는다.

        곡 n개, 구간 s개, 벡터 e개를 저장할 때 보내는 문장은 1번과 4번이 ceil(n / 1000)개씩, 2번과
        3번이 하나씩, 5번이 구간의 ceil(s / 1000)개, 벡터의 모델을 찾는 하나, 벡터의
        ceil(e / 1000)개다. 3번은 버전이 있던 곡이 없으면 보내지 않고, 5번은 구간이 없으면 보내지
        않는다.
        """
        ordered = sorted(tracks, key=lambda track: track.id)
        if not ordered:
            return []
        track_ids = [track.id for track in ordered]
        await self._upsert_and_lock_tracks(ordered)
        latest = await self._latest_version_nos(track_ids)
        if latest:
            await self._session.execute(
                update(TrackVersionModel)
                .where(
                    TrackVersionModel.track_id == any_(_text_array(sorted(latest))),
                    TrackVersionModel.is_current.is_(True),
                )
                .values(is_current=False)
            )
        version_nos = {track.id: latest.get(track.id, 0) + 1 for track in ordered}
        version_ids: dict[str, uuid.UUID] = {}
        for chunk in _chunks(ordered):
            rows = await self._session.execute(
                insert(TrackVersionModel)
                .values(
                    [
                        {
                            "track_id": track.id,
                            "version_no": version_nos[track.id],
                            "is_current": True,
                        }
                        for track in chunk
                    ]
                )
                .returning(TrackVersionModel.track_id, TrackVersionModel.id)
            )
            version_ids.update({row.track_id: row.id for row in rows})
        await self._insert_segments_and_embeddings(
            [(version_ids[track.id], segment) for track in ordered for segment in track.segments]
        )
        return [
            SavedTrackVersion(
                id=track.id, version_no=version_nos[track.id], is_new=track.id not in latest
            )
            for track in ordered
        ]

    async def inspect_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage:
        """찾을 말에 맞는 곡의 수와, sort의 순서로 offset개 건너뛴 limit개의 곡을 문장 둘로 읽는다.

        1. 찾을 말에 맞는 곡의 수를 센다. limit과 offset의 영향을 받지 않는다.
        2. 그 곡들을 _TRACK_ORDERS[sort]의 순서로 건너뛰고 잘라 읽는다. 곡마다 현재 버전을 잇고,
           버전의 수와 현재 버전의 구간 수는 그 곡의 행만 세는 상관 부분 질의로 센다. 옛 버전의
           구간은 세지 않는다. 구간이 없는 곡은 0이고, is_excluded인 곡도 나온다.

        LIMIT과 OFFSET은 값과 상관없이 언제나 bigint로 보낸다. 2^31 이상의 건너뛸 수도 오류 없이
        빈 쪽이 되고, 문장의 글자가 값에 따라 바뀌지 않는다. 담을 수 없는 찾을 말을 받으면 문장을
        보내지 않고 빈 쪽(전체의 수 0)을 돌려준다. 64비트를 넘는 limit이나 offset을 받으면 수만 세고
        곡을 읽는 문장은 보내지 않는다. 전체의 수는 그대로이고 곡들만 비어 있다(ADR-054).
        """
        if query is not None and not _storable_text(query):
            return InspectedTrackPage(total_count=0, tracks=())
        total_count = await self._session.scalar(
            _matching_tracks(select(func.count()).select_from(TrackModel), query)
        )
        if not _storable_bigint(limit) or not _storable_bigint(offset):
            return InspectedTrackPage(total_count=total_count or 0, tracks=())
        version_count = (
            select(func.count())
            .select_from(TrackVersionModel)
            .where(TrackVersionModel.track_id == TrackModel.id)
            .correlate(TrackModel)
            .scalar_subquery()
        )
        segment_count = (
            select(func.count())
            .select_from(TrackSegmentModel)
            .where(TrackSegmentModel.track_version_id == _CURRENT_VERSION.id)
            .correlate(_CURRENT_VERSION)
            .scalar_subquery()
        )
        rows = await self._session.execute(
            _matching_tracks(
                select(
                    TrackModel.id,
                    TrackModel.title,
                    TrackModel.artist,
                    TrackModel.duration_ms,
                    TrackModel.license,
                    TrackModel.is_excluded,
                    TrackModel.created_at,
                    TrackModel.updated_at,
                    _CURRENT_VERSION.version_no.label("current_version_no"),
                    version_count.label("version_count"),
                    segment_count.label("segment_count"),
                ),
                query,
            )
            .order_by(*_TRACK_ORDERS[sort])
            .limit(literal(limit, BigInteger))
            .offset(literal(offset, BigInteger))
        )
        return InspectedTrackPage(
            total_count=total_count or 0,
            tracks=tuple(
                InspectedTrackEntry(
                    id=row.id,
                    title=row.title,
                    artist=row.artist,
                    duration_ms=row.duration_ms,
                    license=row.license,
                    is_excluded=row.is_excluded,
                    current_version_no=row.current_version_no,
                    version_count=row.version_count,
                    segment_count=row.segment_count,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ),
        )

    async def inspect_track(self, track_id: str) -> InspectedTrack | None:
        """곡 하나의 정보와 버전의 목록을 문장 하나로 읽는다. 없으면 None이다.

        버전은 version_no의 내림차순이고, 버전마다 그 버전의 구간 수를 상관 부분 질의로 센다. 곡
        정보와 두 시각은 tracks의 값이다(ADR-060).
        """
        if not _storable_text(track_id):
            return None
        segment_count = (
            select(func.count())
            .select_from(TrackSegmentModel)
            .where(TrackSegmentModel.track_version_id == TrackVersionModel.id)
            .correlate(TrackVersionModel)
            .scalar_subquery()
        )
        rows = (
            await self._session.execute(
                select(
                    TrackModel.id,
                    TrackModel.title,
                    TrackModel.artist,
                    TrackModel.duration_ms,
                    TrackModel.license,
                    TrackModel.attribution,
                    TrackModel.storage_key,
                    TrackModel.is_excluded,
                    TrackModel.created_at,
                    TrackModel.updated_at,
                    TrackVersionModel.version_no,
                    TrackVersionModel.is_current,
                    TrackVersionModel.created_at.label("version_created_at"),
                    segment_count.label("segment_count"),
                )
                .join(TrackVersionModel, TrackVersionModel.track_id == TrackModel.id)
                .where(TrackModel.id == track_id)
                .order_by(TrackVersionModel.version_no.desc())
            )
        ).all()
        if not rows:
            return None
        first = rows[0]
        return InspectedTrack(
            id=first.id,
            title=first.title,
            artist=first.artist,
            duration_ms=first.duration_ms,
            license=first.license,
            attribution=first.attribution,
            storage_key=first.storage_key,
            is_excluded=first.is_excluded,
            created_at=first.created_at,
            updated_at=first.updated_at,
            versions=tuple(
                InspectedTrackVersionEntry(
                    version_no=row.version_no,
                    is_current=row.is_current,
                    created_at=row.version_created_at,
                    segment_count=row.segment_count,
                )
                for row in rows
            ),
        )

    async def inspect_track_version(
        self, track_id: str, version_no: int
    ) -> InspectedTrackVersion | None:
        """버전 하나와 그 버전의 구간을 문장 셋으로 읽는다. 없으면 None이다.

        1. 그 곡의 그 버전을 읽는다. 없으면 여기에서 None을 돌려준다.
        2. 1이 읽은 버전의 id로, 그 버전의 구간에 벡터가 있는 모델과 그 구간의 수를 읽는다. 벡터가
           없는 모델은 나오지 않는다. 모델은 이름의 순서다.
        3. 1이 읽은 버전의 id로 구간과, 구간마다 벡터가 있는 모델의 이름을 읽는다. 구간은 start_ms의
           오름차순이고 같으면 external_id의 순서다. 모델의 이름은 구간마다 이름의 순서로 모은다.
           벡터가 없는 구간도 빠지지 않도록 벡터를 바깥 조인하고, 그때 생기는 NULL은 이름의
           목록에서 뺀다.

        2와 3은 벡터의 값을 읽지 않는다(ADR-063). 버전의 구간 수는 3의 행 수다. 구간이 없는 버전은
        None이 아니라 segments와 embedding_models가 빈 튜플이다. 평가 라벨이 없으면 None이고,
        valence와 arousal은 저장한 값의 가장 짧은 십진 표기다(_from_real).
        """
        if not _storable_text(track_id) or not _storable_integer(version_no):
            return None
        version = (
            await self._session.execute(
                select(
                    TrackVersionModel.id,
                    TrackVersionModel.track_id,
                    TrackVersionModel.version_no,
                    TrackVersionModel.is_current,
                    TrackVersionModel.created_at,
                ).where(
                    TrackVersionModel.track_id == track_id,
                    TrackVersionModel.version_no == version_no,
                )
            )
        ).one_or_none()
        if version is None:
            return None
        models = await self._session.execute(
            select(
                EmbeddingModelModel.name,
                EmbeddingModelModel.dim,
                func.count().label("segment_count"),
            )
            .select_from(SegmentEmbeddingModel)
            .join(TrackSegmentModel, TrackSegmentModel.id == SegmentEmbeddingModel.segment_id)
            .join(
                EmbeddingModelModel,
                EmbeddingModelModel.id == SegmentEmbeddingModel.embedding_model_id,
            )
            .where(TrackSegmentModel.track_version_id == version.id)
            .group_by(EmbeddingModelModel.id)
            .order_by(_MODEL_NAME_ORDER)
        )
        model_names = func.array_remove(
            func.array_agg(aggregate_order_by(EmbeddingModelModel.name, _MODEL_NAME_ORDER)),
            null(),
            type_=ARRAY(Text),
        )
        rows = await self._session.execute(
            select(
                TrackSegmentModel.external_id,
                TrackSegmentModel.start_ms,
                TrackSegmentModel.end_ms,
                TrackSegmentModel.valence,
                TrackSegmentModel.arousal,
                TrackSegmentModel.tags,
                TrackSegmentModel.gems,
                model_names.label("model_names"),
            )
            .select_from(TrackSegmentModel)
            .outerjoin(
                SegmentEmbeddingModel, SegmentEmbeddingModel.segment_id == TrackSegmentModel.id
            )
            .outerjoin(
                EmbeddingModelModel,
                EmbeddingModelModel.id == SegmentEmbeddingModel.embedding_model_id,
            )
            .where(TrackSegmentModel.track_version_id == version.id)
            .group_by(TrackSegmentModel.id)
            .order_by(TrackSegmentModel.start_ms, _SEGMENT_ID_ORDER)
        )
        segments = tuple(
            InspectedSegment(
                external_id=row.external_id,
                start_ms=row.start_ms,
                end_ms=row.end_ms,
                valence=_from_real(row.valence),
                arousal=_from_real(row.arousal),
                tags=None if row.tags is None else tuple(row.tags),
                gems=None if row.gems is None else tuple(row.gems),
                embedding_models=tuple(row.model_names),
            )
            for row in rows
        )
        return InspectedTrackVersion(
            track_id=version.track_id,
            version_no=version.version_no,
            is_current=version.is_current,
            created_at=version.created_at,
            segment_count=len(segments),
            embedding_models=tuple(
                InspectedSegmentModel(name=row.name, dim=row.dim, segment_count=row.segment_count)
                for row in models
            ),
            segments=segments,
        )

    async def search_segments(
        self, vector: Sequence[float], embedding_model_id: int, k: int
    ) -> list[SegmentMatch]:
        """vector와 코사인 거리가 가까운 순서로, 그 모델의 벡터가 있는 구간을 k개까지 돌려준다.

        포트의 약속은 app/core/ports.py의 VectorSearch에 있다. SELECT 한 문장으로 끝난다.

        - 대상은 곡마다 현재 버전(is_current)의 구간 가운데 그 모델의 벡터가 있는 것이다.
          is_excluded인 곡의 구간은 나오지 않는다(ADR-060, D-62).
        - 코사인 거리(pgvector의 <=>)의 계산, 정렬, 자르기는 데이터베이스가 한다. 벡터 인덱스 없이
          모든 구간과 정확하게 비교한다(ADR-002, ADR-019). 거리가 같으면 구간 ID
          (track_segments.id)의 순서다.
        - 모델의 조건은 WHERE에 두고 거리의 식은 SELECT와 ORDER BY에만 쓴다. 벡터의 열은 차원을
          고정하지 않아 차원이 다른 모델의 벡터가 섞여 있으므로, 모델로 거른 행에만 거리를 계산해야
          차원이 다르다는 오류가 나지 않는다.
        - 곡의 정보는 검색과 같은 문장으로 읽는다. 한 곡의 여러 구간을 걸러 내지 않는다.
        - similarity는 1 − 코사인 거리이며 파이썬에서 계산한다(ADR-071).
        - 32비트를 벗어나는 모델 ID나 0 이하의 k를 받으면 문장을 보내지 않고 빈 목록이다. 32비트의
          상한을 넘는 k는 그 상한으로 좁혀 보낸다. 포트는 설정 RECOMMENDATION_TOP_K의 범위와
          상관없이 어떤 k든 받기 때문이다(ADR-054).

        행을 잠그거나 커밋하지 않고, 읽은 결과를 담아 두지 않는다. 사용자를 받지 않으므로 싫어요한
        구간을 빼는 조건은 없다.
        """
        if not _storable_integer(embedding_model_id) or k <= 0:
            return []
        # VECTOR는 list와 numpy 배열만 묶으므로, 포트가 받은 Sequence를 list로 바꾼다.
        distance = SegmentEmbeddingModel.embedding.cosine_distance(list(vector))
        rows = await self._session.execute(
            select(
                TrackModel.id,
                TrackModel.title,
                TrackModel.artist,
                TrackModel.duration_ms,
                TrackModel.license,
                TrackModel.attribution,
                TrackModel.storage_key,
                TrackSegmentModel.id.label("segment_id"),
                TrackSegmentModel.start_ms,
                TrackSegmentModel.end_ms,
                distance.label("distance"),
            )
            .select_from(SegmentEmbeddingModel)
            .join(TrackSegmentModel, TrackSegmentModel.id == SegmentEmbeddingModel.segment_id)
            .join(TrackVersionModel, TrackVersionModel.id == TrackSegmentModel.track_version_id)
            .join(TrackModel, TrackModel.id == TrackVersionModel.track_id)
            .where(
                SegmentEmbeddingModel.embedding_model_id == embedding_model_id,
                TrackVersionModel.is_current.is_(True),
                TrackModel.is_excluded.is_(False),
            )
            .order_by(distance, TrackSegmentModel.id)
            .limit(min(k, _INTEGER_MAX))
        )
        return [
            SegmentMatch(
                track_id=row.id,
                title=row.title,
                artist=row.artist,
                duration_ms=row.duration_ms,
                license=row.license,
                attribution=row.attribution,
                audio_key=row.storage_key,
                segment_id=row.segment_id,
                start_ms=row.start_ms,
                end_ms=row.end_ms,
                similarity=1.0 - float(row.distance),
            )
            for row in rows
        ]

    async def _upsert_and_lock_tracks(self, ordered: Sequence[TrackToStore]) -> None:
        """tracks에 행을 넣거나, 이미 있으면 곡 정보와 updated_at을 새 값으로 덮어쓴다.

        한 문장 안의 행은 적힌 순서대로 넣거나 잠그고, 문장도 그 순서로 보내므로 행은 곡 ID의
        오름차순으로 잠긴다. created_at과 is_excluded는 처음 넣을 때 데이터베이스의 기본값이 정하고,
        storage_key는 처음 넣은 값이다. 셋 다 갱신하지 않는다. updated_at은 데이터베이스의 now()다.

        이미 있는 곡은 storage_key가 넘겨받은 값과 같을 때에만 갱신한다. 다르면 그 곡의 구간과
        벡터가 다른 음원 파일을 기준으로 만든 것이므로 저장하지 않고 RuntimeError를 올린다
        (ADR-061). 바뀐 키는 service의 검증이 먼저 거부하므로, 여기에 오는 것은 이미 적재된 곡을
        읽은 뒤 다른 적재가 같은 곡을 먼저 넣은 경우뿐이다. 그 읽기는 행을 잠그지 않는다. 갱신하지
        않은 행도 ON CONFLICT DO UPDATE가 잠그며, 잠근 뒤의 값으로 견준다. RETURNING은 넣거나 갱신한
        행만 돌려주므로 돌려받지 못한 곡이 그 곡이다. 문장의 수는 늘지 않는다.
        """
        for chunk in _chunks(ordered):
            statement = pg_insert(TrackModel).values(
                [
                    {
                        "id": track.id,
                        "title": track.title,
                        "artist": track.artist,
                        "duration_ms": track.duration_ms,
                        "license": track.license,
                        "attribution": track.attribution,
                        "storage_key": track.storage_key,
                        "updated_at": func.now(),
                    }
                    for track in chunk
                ]
            )
            rows = await self._session.execute(
                statement.on_conflict_do_update(
                    index_elements=[TrackModel.id],
                    set_={
                        "title": statement.excluded.title,
                        "artist": statement.excluded.artist,
                        "duration_ms": statement.excluded.duration_ms,
                        "license": statement.excluded.license,
                        "attribution": statement.excluded.attribution,
                        "updated_at": func.now(),
                    },
                    where=TrackModel.storage_key == statement.excluded.storage_key,
                ).returning(TrackModel.id)
            )
            written = set(rows.scalars())
            refused = [track.id for track in chunk if track.id not in written]
            if refused:
                # 곡 ID만 적는다. 음원 키는 로그에 남기지 않는다(app/admin/service.py).
                raise RuntimeError(
                    "이미 적재된 곡을 다른 음원 키로 저장하려 했다. 저장하지 않는다: "
                    + ", ".join(refused)
                )

    async def _latest_version_nos(self, track_ids: Sequence[str]) -> dict[str, int]:
        """곡 ID에서 그 곡의 가장 큰 version_no로. 버전이 없는 곡은 들지 않는다."""
        rows = await self._session.execute(
            select(
                TrackVersionModel.track_id, func.max(TrackVersionModel.version_no).label("latest")
            )
            .where(TrackVersionModel.track_id == any_(_text_array(track_ids)))
            .group_by(TrackVersionModel.track_id)
        )
        return {row.track_id: row.latest for row in rows}

    async def _insert_segments_and_embeddings(
        self, segments: Sequence[tuple[uuid.UUID, SegmentToStore]]
    ) -> None:
        """구간을 넣고, 돌려받은 구간의 id로 그 구간의 벡터를 넣는다.

        구간의 id는 데이터베이스가 붙인다. 넣은 구간의 id를 (버전, external_id)와 함께 돌려받아
        벡터의 외래 키로 쓴다. external_id는 한 버전 안에서 겹치지 않는다.

        벡터의 모델은 이름으로 찾는다. 벡터에 든 모델의 이름과 id를 문장 하나로 읽고, 등록되지 않은
        이름이면 모델의 id 자리에 NULL을 넣어 제약 위반으로 거부되게 한다. 그 모델의 벡터만 빼고
        저장하지 않는다(ADR-043). 벡터는 받은 값 그대로 넣으며, 정규화하거나 차원을 맞추지 않는다
        (ADR-045).
        """
        if not segments:
            return
        segment_ids: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
        for chunk in _chunks(segments):
            rows = await self._session.execute(
                insert(TrackSegmentModel)
                .values(
                    [
                        {
                            "track_version_id": version_id,
                            "external_id": segment.external_id,
                            "start_ms": segment.start_ms,
                            "end_ms": segment.end_ms,
                            "valence": _as_real(segment.valence),
                            "arousal": _as_real(segment.arousal),
                            # 평가 라벨이 없으면 JSON의 null이 아니라 SQL의 NULL이다
                            # (ARCHITECTURE.md 6절).
                            "tags": null() if segment.tags is None else list(segment.tags),
                            "gems": null() if segment.gems is None else list(segment.gems),
                        }
                        for version_id, segment in chunk
                    ]
                )
                .returning(
                    TrackSegmentModel.track_version_id,
                    TrackSegmentModel.external_id,
                    TrackSegmentModel.id,
                )
            )
            segment_ids.update({(row.track_version_id, row.external_id): row.id for row in rows})
        model_names = sorted({name for _, segment in segments for name in segment.embeddings})
        if not model_names:
            return
        model_rows = await self._session.execute(
            select(EmbeddingModelModel.name, EmbeddingModelModel.id).where(
                EmbeddingModelModel.name == any_(_text_array(model_names))
            )
        )
        model_ids = {row.name: row.id for row in model_rows}
        embeddings = [
            {
                "segment_id": segment_ids[(version_id, segment.external_id)],
                "embedding_model_id": model_ids.get(name, null()),
                "embedding": list(values),
            }
            for version_id, segment in segments
            for name, values in segment.embeddings.items()
        ]
        for chunk in _chunks(embeddings):
            await self._session.execute(insert(SegmentEmbeddingModel).values(list(chunk)))


def _chunks[T](items: Sequence[T]) -> Iterator[Sequence[T]]:
    """items를 순서대로 _ROWS_PER_STATEMENT개씩 나눈 조각."""
    for start in range(0, len(items), _ROWS_PER_STATEMENT):
        yield items[start : start + _ROWS_PER_STATEMENT]


def _text_array(values: Sequence[str]) -> BindParameter[Sequence[str]]:
    """text[] 매개변수 하나. 목록이 길어도 문장의 매개변수는 하나이므로 나누지 않는다."""
    return bindparam(None, value=list(values), type_=ARRAY(Text))


def _matching_tracks[*Ts](statement: Select[*Ts], query: str | None) -> Select[*Ts]:
    """statement에 곡마다 현재 버전을 잇고, 찾을 말에 맞는 곡만 남긴다. 목록의 두 문장이 함께 쓴다.

    두 문장이 같은 조건을 써야 전체의 수와 쪽의 곡이 어긋나지 않는다. 찾을 말은 곡 ID의 앞부분,
    제목, 아티스트에 견주며 대소문자를 가리지 않는다(ILIKE). SQLAlchemy의 autoescape가 찾을 말의
    와일드카드(%, _)와 이스케이프 문자 '/' 앞에 '/'를 붙이고 문장에 ESCAPE '/'를 달므로, 세 글자는
    글자 그대로 찾는다. 이스케이프 문자가 '/'이므로 \\도 글자 그대로이며 오류가 되지 않는다. 찾을
    말은 매개변수로 보낸다(docs/API.md 4.12절).
    """
    statement = statement.join(_CURRENT_VERSION, _CURRENT_VERSION_OF_TRACK)
    if query is None:
        return statement
    return statement.where(
        or_(
            TrackModel.id.istartswith(query, autoescape=True),
            TrackModel.title.icontains(query, autoescape=True),
            TrackModel.artist.icontains(query, autoescape=True),
        )
    )


def _storable_text(value: str) -> bool:
    """데이터베이스의 text에 담을 수 있는 문자열인지. 담을 수 없으면 그 값의 행도 있을 수 없다."""
    return _UNSTORABLE_CHARACTER.search(value) is None


def _storable_integer(value: int) -> bool:
    """데이터베이스의 integer(32비트)에 담을 수 있는 번호인지. 담을 수 없으면 그 행도 없다."""
    return _INTEGER_MIN <= value <= _INTEGER_MAX


def _storable_bigint(value: int) -> bool:
    """데이터베이스의 bigint(64비트)에 담을 수 있는 수인지. LIMIT과 OFFSET에 보낼 수 있는지다."""
    return _BIGINT_MIN <= value <= _BIGINT_MAX


def _as_real(value: float | None) -> float | None:
    """REAL(32비트 실수) 컬럼에 넣을 값. 32비트 실수로 반올림한 값이며 None은 그대로다.

    PostgreSQL은 64비트 실수를 REAL로 바꾸다 0이 아닌 값이 0이 되면 underflow 오류를 낸다. 그래서
    절댓값이 아주 작은 값(약 7e-46 미만)이 500이 되지 않도록, 컬럼이 담을 값으로 먼저 반올림해
    넘긴다. 그 값은 0이 된다. 장면의 평가 라벨(app/books/repository.py)과 같은 규칙이다.
    """
    if value is None:
        return None
    (rounded,) = struct.unpack("f", struct.pack("f", value))
    return rounded


def _from_real(value: float | None) -> float | None:
    """REAL(32비트 실수) 컬럼에서 읽은 값을, 같은 32비트 실수가 되는 가장 짧은 십진 표기의 값으로.

    _as_real의 짝이다. asyncpg는 REAL을 64비트 실수로 넓혀 돌려주므로, 묶음에 -0.6으로 적은 값이
    -0.6000000238418579가 된다. 유효 숫자를 한 자리씩 늘려 같은 32비트 실수로 돌아오는 첫 표기를
    고르므로, 32비트 실수가 담는 자릿수 안에서 적은 값은 적은 그대로 나온다(docs/API.md 4.12절,
    ADR-053). 장면의 평가 라벨(app/books/repository.py)과 같은 규칙이다.

    자릿수마다 읽은 값을 사이에 둔 두 표기(내림과 올림)를 가까운 것부터 시험한다. 2의 거듭제곱에서는
    아래쪽 반올림 구간이 위쪽의 절반이라, 가장 가까운 표기만 시험하면 반대쪽의 더 짧은 표기를
    놓친다(2^-96). 0은 부호와 함께, None과 유한하지 않은 값은 그대로 돌려준다.
    """
    if value is None or value == 0 or not math.isfinite(value):
        return value
    stored = struct.pack("f", value)
    exact = Decimal(value)
    for digits in range(1, _REAL_ROUND_TRIP_DIGITS + 1):
        unit = Decimal(1).scaleb(exact.adjusted() - digits + 1)
        for rounding in (ROUND_HALF_EVEN, ROUND_FLOOR, ROUND_CEILING):
            candidate = float(exact.quantize(unit, rounding))
            if struct.pack("f", candidate) == stored:
                return candidate
    return float(f"{value:.{_REAL_ROUND_TRIP_DIGITS}g}")


def get_music_repository(session: DbSession) -> MusicRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return MusicRepository(session)
