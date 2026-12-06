"""검증을 마친 곡들을 저장하고, 등록된 임베딩 모델과 이미 적재된 곡을 읽는 repository.

스키마는 docs/ARCHITECTURE.md 6절의 음악 영역에, 저장의 순서는 docs/API.md 4.9절의 동작 순서(음악
묶음)에 있다. 곡마다 버전으로 쌓는 이유는 docs/ADR.md의 ADR-060에 있다. 이 모듈이 지키는 것은 다음과
같다.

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
- 데이터베이스가 담을 수 없는 문자열(U+0000이나 짝이 없는 서로게이트가 든 값)은 찾는 질의에 넣기
  전에 걸러 "없음"으로 다룬다. 질의의 예외를 잡아 바꾸지 않는다(ADR-054).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import re
import struct
import uuid
from collections.abc import Iterator, Sequence

from sqlalchemy import (
    ARRAY,
    BindParameter,
    Text,
    any_,
    bindparam,
    func,
    insert,
    null,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import DbSession
from app.core.models import EmbeddingModelModel
from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    SavedTrackVersion,
    SegmentToStore,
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


class MusicRepository:
    """MusicStore(app/core/ports.py)를 구조적으로 만족한다.

    곡이나 버전을 지우고 is_excluded를 바꾸고 임베딩 모델을 넣고 빼는 메서드는 두지 않는다. 그 일은
    SQL로만 한다(ADR-043, D-62).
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
           기다린다(ADR-060).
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

    async def _upsert_and_lock_tracks(self, ordered: Sequence[TrackToStore]) -> None:
        """tracks에 행을 넣거나, 이미 있으면 곡 정보와 updated_at을 새 값으로 덮어쓴다.

        한 문장 안의 행은 적힌 순서대로 넣거나 잠그고, 문장도 그 순서로 보내므로 행은 곡 ID의
        오름차순으로 잠긴다. created_at과 is_excluded는 처음 넣을 때 데이터베이스의 기본값이 정하고,
        storage_key는 처음 넣은 값이다. 셋 다 갱신하지 않는다. updated_at은 데이터베이스의 now()다.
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
            await self._session.execute(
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
                )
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


def _storable_text(value: str) -> bool:
    """데이터베이스의 text에 담을 수 있는 문자열인지. 담을 수 없으면 그 값의 행도 있을 수 없다."""
    return _UNSTORABLE_CHARACTER.search(value) is None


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


def get_music_repository(session: DbSession) -> MusicRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return MusicRepository(session)
