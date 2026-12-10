"""위치 알림의 테스트가 함께 쓰는 도우미.

- FakeSceneReader, FakeVectorSearch, FakeRecommendationStore: SceneReader, VectorSearch,
  RecommendationStore 포트(app/core/ports.py)의 가짜. 데이터베이스와 네트워크에 닿지 않고, 불린
  기능과 받은 인자를 calls에 부른 순서대로 남긴다. 세 가짜에 같은 목록을 넘기면 가짜들에 걸친
  호출의 순서를 한 목록에서 볼 수 있다.
- normal_state_books(), normal_state_tracks(): docs/backlog/epic-6/testcase.md 머리의 "정상 상태"의
  책과 곡을 저장할 수 있는 BookToStore와 TrackToStore로 만든다. 부를 때마다 새 객체를 돌려준다.
  replace_scene()은 그 가운데 장면 하나의 값만 바꾼 책들을 돌려준다.
- normal_fakes(): "정상 상태"(또는 케이스가 한 곳을 바꾼 상태)를 세 가짜에 담고, 장면과 구간과
  모델을 testcase.md의 이름으로 찾을 수 있게 돌려준다.
- add_embedding_models(), save_normal_books(), store_normal_books(): "정상 상태"의 모델과 책을 실제
  데이터베이스에 만든다. 책은 저장 기능(BooksRepository.save_book_version)으로 넣고, 장면과 모델을
  testcase.md의 이름으로 찾을 수 있게 StoredBooks로 돌려준다. 저장소와 경로의 통합 테스트가 쓴다.
- save_normal_tracks(), store_normal_tracks(): "정상 상태"의 모델과 곡을 실제 데이터베이스에 만든다.
  곡은 저장 기능(MusicRepository.save_track_versions)으로 넣고, 모델과 현재 버전의 구간을
  testcase.md의 이름으로 찾을 수 있게 StoredTracks로 돌려준다. 책의 도우미와 어느 쪽을 먼저 불러도,
  둘 다 불러도 된다.
- add_normal_users(): "정상 상태"의 두 사용자(reader, other)를 실제 데이터베이스의 users에 넣는다.
  ID는 READER_ID, OTHER_ID이므로 가짜를 쓰는 테스트와 실제 데이터베이스를 쓰는 테스트가 같은 사용자
  ID를 쓴다.
- store_normal_logins(): 그 두 사용자를 add_normal_users로 넣고, 허용 목록에 user로 올린 뒤 사람마다
  로그인 상태를 만들어 쿠키 값을 돌려준다. TestClient로 관문을 지나는 경로의 통합 테스트가 쓴다.
- M4, OTHER4, NORMAL_MODELS, READER_ID, OTHER_ID: testcase.md의 모델과 사용자. 책 ID(BOOK_A,
  BOOK_B)와 Spotify 트랙 ID(ID1, ID2)는 tests/support/reading_progress.py와
  tests/support/streaming.py에서 가져온 것이며, 여기에서 가져다 써도 된다.

testcase.md의 book_a, book_b는 케이스가 책을 부르는 이름이고, 책 ID는 BOOK_A, BOOK_B다. 곡 ID
(track_a, track_b)와 장면, 구간의 ID(s1, a1 등)는 testcase.md 그대로다.

위치 알림의 저장소, service, 경로의 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_recommendation.py가 본다.
"""

import asyncio
import json
import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import security
from app.core.database import create_engine, create_session_factory
from app.core.ports import (
    BookToStore,
    CandidateToStore,
    ChapterScenes,
    MentionedTrack,
    SceneSpan,
    SceneToStore,
    SegmentMatch,
    SegmentToStore,
    StreamingTrackRef,
    TrackToStore,
)
from tests.support.books import save_and_commit
from tests.support.music import save_tracks_and_commit
from tests.support.reading_progress import BOOK_A, BOOK_B, book_with_chapters
from tests.support.streaming import ID1, ID2

M4 = "m4"
OTHER4 = "other4"
NORMAL_MODELS = ((M4, 4), (OTHER4, 4))  # (이름, 차원). 테스트가 embedding_models에 넣는다.
READER_ID = UUID("11111111-1111-4111-8111-111111111111")  # 가짜에 쓰는 사용자 reader의 ID
OTHER_ID = UUID("22222222-2222-4222-8222-222222222222")  # 가짜에 쓰는 사용자 other의 ID

# normal_fakes가 모델에 붙이는 ID. 서로 다르고, 위치나 차원과 헷갈리지 않는 값이다.
_FAKE_MODEL_IDS = dict(zip((name for name, _ in NORMAL_MODELS), (41, 47), strict=True))

# 가짜의 장면 ID와 구간 ID를 만드는 이름공간. 값 자체에는 뜻이 없다.
_FAKE_ID_NAMESPACE = UUID("5d1c7e0a-6f42-4b8e-9a3d-2c4f8e6b1a90")


# --- 정상 상태의 책과 곡 (docs/backlog/epic-6/testcase.md 머리) -----------------------------


def _spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def _scene(
    external_id: str,
    start: int,
    end: int,
    embeddings: Mapping[str, Sequence[float]],
    tracks: Sequence[MentionedTrack] = (),
) -> SceneToStore:
    """평가 라벨이 없는 장면. 캡션은 장면마다 다른 영어 문장이다."""
    return SceneToStore(
        external_id=external_id,
        start_sentence_idx=start,
        end_sentence_idx=end,
        caption=f"placeholder caption for scene {external_id}",
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        mentioned_tracks=tuple(tracks),
        embeddings={name: list(vector) for name, vector in embeddings.items()},
    )


def normal_state_books() -> tuple[BookToStore, ...]:
    """testcase.md 머리의 "정상 상태"의 책. 저장하는 순서로 book_a의 버전 1, 버전 2, book_b다.

    - book_a의 버전 1과 버전 2는 ID가 같은 책 둘이다. 저장소는 같은 ID의 책을 저장할 때마다 새
      버전을 만들므로, 이 순서로 저장하면 버전 1(옛 버전)과 버전 2(최신)가 된다.
    - 버전 1: 1장(문장 0~199), 장면 old(0~199, 언급된 곡 없음, m4 [1,0,0,0]).
    - 버전 2: 1장(0~99), 2장(100~149). 장면 s1(10~29, m4 [1,0,0,0]), s2(30~49, 언급된 곡
      (Song A, Artist A, ID1), (Song B, 아티스트 없음, ID 없음), (Song C, Artist C, ID2), m4
      [0,1,0,0]), s3(60~79, m4 [0,0,1,0]), s4(100~119, 언급된 곡 (Song E, 아티스트 없음, ID 없음),
      m4 [1,0,0,0]).
    - book_b: 1장(0~39). 장면 t1(0~19, 언급된 곡 (Song D, Artist D, ID1), other4 [1,0,0,0]),
      t2(20~39, 언급된 곡 없음, other4 [0,1,0,0]). m4의 벡터는 없다.
    - testcase.md가 정하지 않은 값: 책의 제목과 언어, 챕터의 제목과 본문은
      tests/support/reading_progress.py의 book_with_chapters가 만든 것이다(문장마다 다른 글,
      챕터마다 문단 하나). 장면의 캡션은 장면마다 다른 영어 문장이고, 평가 라벨은 모두 None이다.
    - 벡터는 모두 길이가 1이다.
    """
    book_a_v1 = replace(
        book_with_chapters(BOOK_A, [(0, 199)]),
        scenes=(_scene("old", 0, 199, {M4: [1.0, 0.0, 0.0, 0.0]}),),
    )
    book_a_v2 = replace(
        book_with_chapters(BOOK_A, [(0, 99), (100, 149)]),
        scenes=(
            _scene("s1", 10, 29, {M4: [1.0, 0.0, 0.0, 0.0]}),
            _scene(
                "s2",
                30,
                49,
                {M4: [0.0, 1.0, 0.0, 0.0]},
                (
                    MentionedTrack(title="Song A", artist="Artist A", refs=(_spotify(ID1),)),
                    MentionedTrack(title="Song B", artist=None),
                    MentionedTrack(title="Song C", artist="Artist C", refs=(_spotify(ID2),)),
                ),
            ),
            _scene("s3", 60, 79, {M4: [0.0, 0.0, 1.0, 0.0]}),
            _scene(
                "s4",
                100,
                119,
                {M4: [1.0, 0.0, 0.0, 0.0]},
                (MentionedTrack(title="Song E", artist=None),),
            ),
        ),
    )
    book_b = replace(
        book_with_chapters(BOOK_B, [(0, 39)]),
        scenes=(
            _scene(
                "t1",
                0,
                19,
                {OTHER4: [1.0, 0.0, 0.0, 0.0]},
                (MentionedTrack(title="Song D", artist="Artist D", refs=(_spotify(ID1),)),),
            ),
            _scene("t2", 20, 39, {OTHER4: [0.0, 1.0, 0.0, 0.0]}),
        ),
    )
    return (book_a_v1, book_a_v2, book_b)


def replace_scene(
    books: Sequence[BookToStore], external_id: str, /, **changes: Any
) -> tuple[BookToStore, ...]:
    """external_id의 장면 하나만 dataclasses.replace(장면, **changes)로 바꾼 책들.

    그 밖의 책, 챕터, 장면은 받은 객체 그대로이고, 받은 책은 바꾸지 않는다. 그 ID의 장면이 책들에
    걸쳐 정확히 하나가 아니면 ValueError를 올린다. 앞의 두 인자는 자리로만 받으므로, changes로
    장면의 external_id도 바꿀 수 있다.
    """
    found = sum(1 for book in books for scene in book.scenes if scene.external_id == external_id)
    if found != 1:
        raise ValueError(f"장면 {external_id}가 {found}개다. 정확히 하나여야 한다.")
    return tuple(
        replace(
            book,
            scenes=tuple(
                replace(scene, **changes) if scene.external_id == external_id else scene
                for scene in book.scenes
            ),
        )
        for book in books
    )


def _segment(
    external_id: str, start_ms: int, end_ms: int, vector: Sequence[float]
) -> SegmentToStore:
    """평가 라벨이 없고, m4의 벡터 하나를 가진 구간."""
    return SegmentToStore(
        external_id=external_id,
        start_ms=start_ms,
        end_ms=end_ms,
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        embeddings={M4: list(vector)},
    )


def normal_state_tracks() -> tuple[TrackToStore, ...]:
    """testcase.md 머리의 "정상 상태"의 곡 둘(track_a, track_b). 부를 때마다 새 객체다.

    - track_a: Quiet Streets, Example Artist, 180000, CC-BY-4.0, 구간 a1(0~40000, [1,0,0,0])과
      a2(40000~95000, [0.6,0.8,0,0]).
    - track_b: Moonlight Sonata, Example Pianist, 240000, CC-PDM-1.0, 구간 b1(10000~70000,
      [0,1,0,0]).
    - 구간의 벡터는 m4의 것이고 길이가 1이다. 평가 라벨은 없다.

    tests/support/music.py의 normal_tracks()(Epic 5의 "정상 묶음", 512차원, track_c 포함)와는 다른
    것이다.
    """
    return (
        TrackToStore(
            id="track_a",
            title="Quiet Streets",
            artist="Example Artist",
            duration_ms=180000,
            license="CC-BY-4.0",
            attribution="Quiet Streets by Example Artist, CC BY 4.0",
            storage_key="audio/track_a.mp3",
            segments=(
                _segment("a1", 0, 40000, [1.0, 0.0, 0.0, 0.0]),
                _segment("a2", 40000, 95000, [0.6, 0.8, 0.0, 0.0]),
            ),
        ),
        TrackToStore(
            id="track_b",
            title="Moonlight Sonata",
            artist="Example Pianist",
            duration_ms=240000,
            license="CC-PDM-1.0",
            attribution="Moonlight Sonata, performed by Example Pianist",
            storage_key="audio/track_b.mp3",
            segments=(_segment("b1", 10000, 70000, [0.0, 1.0, 0.0, 0.0]),),
        ),
    )


# --- 가짜의 ID ----------------------------------------------------------------------------------


def fake_scene_id(book_id: str, version_no: int, external_id: str) -> UUID:
    """가짜가 장면에 붙이는 ID. 같은 인자에는 같은 UUID를, 다른 인자에는 다른 UUID를 돌려준다."""
    return uuid.uuid5(_FAKE_ID_NAMESPACE, json.dumps(["scene", book_id, version_no, external_id]))


def fake_segment_id(track_id: str, external_id: str) -> UUID:
    """가짜가 구간에 붙이는 ID. 같은 인자에는 같은 UUID를, 다른 인자에는 다른 UUID를 돌려준다."""
    return uuid.uuid5(_FAKE_ID_NAMESPACE, json.dumps(["segment", track_id, external_id]))


def _versions(books: Sequence[BookToStore]) -> list[tuple[BookToStore, int]]:
    """책마다 그 버전 번호. 같은 ID의 책이 books에 나온 순서대로 1부터 센다."""
    counts: dict[str, int] = {}
    numbered: list[tuple[BookToStore, int]] = []
    for book in books:
        counts[book.id] = counts.get(book.id, 0) + 1
        numbered.append((book, counts[book.id]))
    return numbered


def _model_names(model_ids: Mapping[str, int], embedding_model_id: int) -> list[str]:
    return [name for name, model_id in model_ids.items() if model_id == embedding_model_id]


# --- 가짜 셋 ------------------------------------------------------------------------------------


class FakeSceneReader:
    """SceneReader의 가짜. 데이터베이스에 닿지 않는다.

    - books: 저장하는 순서의 책들. 같은 ID의 책 가운데 뒤에 온 것이 최신 버전이며, 버전 번호는 같은
      ID의 책이 나온 순서대로 1부터다. 장면의 ID는 fake_scene_id(책 ID, 버전 번호, 장면 ID)다.
    - model_ids: 모델의 이름에서 ID로 간다. get_scene_vector가 받은 ID의 모델을 이것으로 찾는다.
    - calls: 불린 기능과 받은 인자를 부른 순서대로 남긴다. ("find_scenes", book_id, chapter_no,
      first_sentence_idx, last_sentence_idx)와 ("get_scene_vector", scene_id, embedding_model_id)의
      모양이다. 생성자에 목록을 넘기면 그 목록에 남긴다.

    find_scenes는 최신 버전의 챕터와 장면만 본다. 장면은 포트의 겹침 조건 그대로 가리고 포트가
    정한 순서(start_sentence_idx, 같으면 장면 ID)로 돌려주며, 받은 범위가 챕터 안인지는 보지 않는다.
    get_scene_vector는 books에 든 모든 버전의 장면에서 찾는다.
    """

    def __init__(
        self,
        books: Sequence[BookToStore] = (),
        *,
        model_ids: Mapping[str, int] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.books: tuple[BookToStore, ...] = tuple(books)
        self.model_ids: dict[str, int] = dict(model_ids or {})
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls

    async def find_scenes(
        self, book_id: str, chapter_no: int, first_sentence_idx: int, last_sentence_idx: int
    ) -> ChapterScenes | None:
        self.calls.append(
            ("find_scenes", book_id, chapter_no, first_sentence_idx, last_sentence_idx)
        )
        latest = [(book, no) for book, no in _versions(self.books) if book.id == book_id]
        if not latest:
            return None
        book, version_no = latest[-1]
        chapter = next((c for c in book.chapters if c.chapter_no == chapter_no), None)
        if chapter is None:
            return None
        spans = [
            SceneSpan(
                id=fake_scene_id(book.id, version_no, scene.external_id),
                start_sentence_idx=scene.start_sentence_idx,
                end_sentence_idx=scene.end_sentence_idx,
                mentioned_tracks=scene.mentioned_tracks,
            )
            for scene in book.scenes
            if scene.start_sentence_idx <= last_sentence_idx
            and scene.end_sentence_idx >= first_sentence_idx
        ]
        spans.sort(key=lambda span: (span.start_sentence_idx, span.id))
        return ChapterScenes(
            first_sentence_idx=chapter.first_sentence_idx,
            last_sentence_idx=chapter.last_sentence_idx,
            scenes=tuple(spans),
        )

    async def get_scene_vector(
        self, scene_id: UUID, embedding_model_id: int
    ) -> Sequence[float] | None:
        self.calls.append(("get_scene_vector", scene_id, embedding_model_id))
        names = _model_names(self.model_ids, embedding_model_id)
        for book, version_no in _versions(self.books):
            for scene in book.scenes:
                if fake_scene_id(book.id, version_no, scene.external_id) != scene_id:
                    continue
                for name in names:
                    if name in scene.embeddings:
                        return list(scene.embeddings[name])
                return None
        return None


class FakeVectorSearch:
    """VectorSearch의 가짜. 데이터베이스에 닿지 않는다.

    - tracks: 모든 구간이 "현재 버전이고 검색에서 빼지 않은 곡의 구간"이다. 구간의 ID는
      fake_segment_id(곡 ID, 구간 ID)다.
    - model_ids: 모델의 이름에서 ID로 간다. 받은 ID의 모델의 벡터가 있는 구간만 대상이다.
    - calls: ("search_segments", tuple(vector), embedding_model_id, k)의 모양으로 부른 순서대로
      남긴다. 생성자에 목록을 넘기면 그 목록에 남긴다.

    순서와 유사도는 실제 구현과 같은 규칙으로 낸다. 유사도는 받은 벡터와 구간의 벡터의 코사인
    유사도(내적을 두 길이의 곱으로 나눈 값)를 계산한 것이며 반올림하지 않는다. 유사도가 큰
    순서이고, 같으면 구간 ID(UUID)의 순서이며, k개까지만 돌려준다. 곡 정보는 그 구간이 든 곡의
    값이고 audio_key는 그 곡의 storage_key다.
    """

    def __init__(
        self,
        tracks: Sequence[TrackToStore] = (),
        *,
        model_ids: Mapping[str, int] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.tracks: tuple[TrackToStore, ...] = tuple(tracks)
        self.model_ids: dict[str, int] = dict(model_ids or {})
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls

    async def search_segments(
        self, vector: Sequence[float], embedding_model_id: int, k: int
    ) -> list[SegmentMatch]:
        self.calls.append(("search_segments", tuple(vector), embedding_model_id, k))
        names = _model_names(self.model_ids, embedding_model_id)
        matches: list[SegmentMatch] = []
        for track in self.tracks:
            for segment in track.segments:
                stored = next(
                    (segment.embeddings[name] for name in names if name in segment.embeddings),
                    None,
                )
                if stored is None:
                    continue
                matches.append(
                    SegmentMatch(
                        track_id=track.id,
                        title=track.title,
                        artist=track.artist,
                        duration_ms=track.duration_ms,
                        license=track.license,
                        attribution=track.attribution,
                        audio_key=track.storage_key,
                        segment_id=fake_segment_id(track.id, segment.external_id),
                        start_ms=segment.start_ms,
                        end_ms=segment.end_ms,
                        similarity=_cosine_similarity(vector, stored),
                    )
                )
        matches.sort(key=lambda match: (-match.similarity, match.segment_id))
        return matches[:k]


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


@dataclass(frozen=True)
class FakeRecord:
    """FakeRecommendationStore가 기억하는 선곡 기록 하나.

    candidate는 save_candidates가 받은 후보이며, add_record로 심은 기록에는 없다(None).
    """

    user_id: UUID
    scene_id: UUID
    candidate: CandidateToStore | None = None


class FakeRecommendationStore:
    """RecommendationStore의 가짜. 데이터베이스에 닿지 않는다.

    - models: find_embedding_model_id가 찾는 모델의 이름에서 ID로 간다. 생성자에 넘긴 사전을
      복사해 쥐며, 테스트가 더하고 뺄 수 있다.
    - save_error: 있으면 save_candidates가 호출을 기록한 뒤 그 예외를 던지고 아무것도 기억하지
      않는다.
    - issued: save_candidates가 호출마다 돌려준 선곡 ID의 튜플. 빈 목록을 받은 호출은 ()다.
    - records: 선곡 ID에서 그 기록(받은 사용자, 장면, 후보)으로 간다. save_candidates와 add_record가
      더한다.
    - calls: 포트의 기능과 받은 인자를 부른 순서대로 남긴다. ("find_embedding_model_id", name),
      ("save_candidates", user_id, scene_id, embedding_model_id, tuple(candidates)),
      ("find_scene_id", recommendation_id, user_id)의 모양이다. add_record는 포트의 기능이 아니므로
      남기지 않는다. 생성자에 목록을 넘기면 그 목록에 남긴다.

    save_candidates는 후보마다 새 UUID를 만들어 받은 순서대로 돌려준다. 부를 때마다 다른 ID다.
    find_scene_id는 선곡 ID와 사용자가 모두 같은 기록의 장면 ID를 돌려주고, 없으면 None이다.
    """

    def __init__(
        self,
        *,
        model_ids: Mapping[str, int] | None = None,
        save_error: Exception | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.models: dict[str, int] = dict(model_ids or {})
        self.save_error = save_error
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls
        self.issued: list[tuple[UUID, ...]] = []
        self.records: dict[UUID, FakeRecord] = {}

    async def find_embedding_model_id(self, name: str) -> int | None:
        self.calls.append(("find_embedding_model_id", name))
        return self.models.get(name)

    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]:
        received = tuple(candidates)
        self.calls.append(("save_candidates", user_id, scene_id, embedding_model_id, received))
        if self.save_error is not None:
            raise self.save_error
        ids = tuple(uuid.uuid4() for _ in received)
        for recommendation_id, candidate in zip(ids, received, strict=True):
            self.records[recommendation_id] = FakeRecord(user_id, scene_id, candidate)
        self.issued.append(ids)
        return list(ids)

    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None:
        self.calls.append(("find_scene_id", recommendation_id, user_id))
        record = self.records.get(recommendation_id)
        if record is None or record.user_id != user_id:
            return None
        return record.scene_id

    def add_record(self, *, user_id: UUID, scene_id: UUID) -> UUID:
        """이미 있는 선곡 기록 하나를 심고 그 선곡 ID를 돌려준다.

        포트의 기능이 아니므로 calls와 issued에는 남기지 않는다.
        """
        recommendation_id = uuid.uuid4()
        self.records[recommendation_id] = FakeRecord(user_id, scene_id)
        return recommendation_id


# --- 정상 상태를 담은 가짜 ----------------------------------------------------------------------


@dataclass(frozen=True)
class NormalFakes:
    """normal_fakes가 돌려주는 세 가짜와, testcase.md의 이름으로 찾는 ID."""

    scenes: FakeSceneReader
    search: FakeVectorSearch
    store: FakeRecommendationStore
    calls: list[tuple[object, ...]]  # 세 가짜가 함께 남기는 기록
    model_ids: Mapping[str, int]  # "m4", "other4" → 가짜의 모델 ID
    scene_ids: Mapping[str, UUID]  # "old", "s1", "s2", "s3", "s4", "t1", "t2" → 장면 ID
    segment_ids: Mapping[str, UUID]  # "a1", "a2", "b1" → 구간 ID


def normal_fakes(
    *,
    books: Sequence[BookToStore] | None = None,
    tracks: Sequence[TrackToStore] | None = None,
) -> NormalFakes:
    """책과 곡을 담은 세 가짜. 넘기지 않으면 normal_state_books()와 normal_state_tracks()다.

    - 세 가짜는 같은 calls 목록(처음에는 비어 있음)과 같은 모델 ID를 쓴다. store.models에는 m4와
      other4가 있다. 선곡 기록은 하나도 없다.
    - scene_ids와 segment_ids는 장면과 구간의 external_id에서 가짜의 ID로 간다. old처럼 옛 버전의
      장면도 ID가 있다. external_id가 책과 버전에 걸쳐(구간은 곡에 걸쳐) 겹치면 이름으로 찾을 수
      없으므로 ValueError를 올린다.
    """
    books = normal_state_books() if books is None else tuple(books)
    tracks = normal_state_tracks() if tracks is None else tuple(tracks)
    scene_ids: dict[str, UUID] = {}
    for book, version_no in _versions(books):
        for scene in book.scenes:
            if scene.external_id in scene_ids:
                raise ValueError(f"장면 ID {scene.external_id}가 책과 버전에 걸쳐 겹친다.")
            scene_ids[scene.external_id] = fake_scene_id(book.id, version_no, scene.external_id)
    segment_ids: dict[str, UUID] = {}
    for track in tracks:
        for segment in track.segments:
            if segment.external_id in segment_ids:
                raise ValueError(f"구간 ID {segment.external_id}가 곡에 걸쳐 겹친다.")
            segment_ids[segment.external_id] = fake_segment_id(track.id, segment.external_id)
    calls: list[tuple[object, ...]] = []
    model_ids = dict(_FAKE_MODEL_IDS)
    return NormalFakes(
        scenes=FakeSceneReader(books, model_ids=model_ids, calls=calls),
        search=FakeVectorSearch(tracks, model_ids=model_ids, calls=calls),
        store=FakeRecommendationStore(model_ids=model_ids, calls=calls),
        calls=calls,
        model_ids=model_ids,
        scene_ids=scene_ids,
        segment_ids=segment_ids,
    )


# --- 정상 상태를 담은 데이터베이스 --------------------------------------------------------------


@dataclass(frozen=True)
class StoredBooks:
    """save_normal_books가 돌려주는, 데이터베이스에 저장한 책을 testcase.md의 이름으로 찾는 ID."""

    model_ids: Mapping[str, int]  # 모델의 이름 → embedding_models.id ("m4", "other4")
    scene_ids: Mapping[str, UUID]  # 장면의 external_id → scenes.id ("old", "s1" … "s4", "t1", "t2")


async def add_embedding_models(
    session_factory: async_sessionmaker[AsyncSession],
    models: Sequence[tuple[str, int]] = NORMAL_MODELS,
) -> dict[str, int]:
    """(이름, 차원)의 모델 가운데 아직 없는 것만 embedding_models에 넣고 커밋한다.

    받은 이름마다의 ID를 받은 순서로 돌려준다. 이미 있는 이름은 넣지 않으므로 두 번 불러도 오류가
    없고 같은 ID다. 이미 있는 모델의 차원은 고치지 않는다. clean_db가 테스트마다 이 테이블을
    마이그레이션이 넣은 두 모델로 되돌리므로, 넣은 모델은 다음 테스트에 남지 않는다.
    """
    names = [name for name, _ in models]
    async with session_factory() as session:
        if models:
            await session.execute(
                text(
                    "INSERT INTO embedding_models (name, dim) VALUES (:name, :dim) "
                    "ON CONFLICT (name) DO NOTHING"
                ),
                [{"name": name, "dim": dim} for name, dim in models],
            )
        rows = await session.execute(
            text("SELECT name, id FROM embedding_models WHERE name = ANY(:names)"),
            {"names": names},
        )
        ids = {row.name: row.id for row in rows}
        await session.commit()
    return {name: ids[name] for name in names}


async def save_normal_books(
    session_factory: async_sessionmaker[AsyncSession],
    books: Sequence[BookToStore] | None = None,
) -> StoredBooks:
    """m4와 other4를 넣고, books(넘기지 않으면 normal_state_books())를 받은 순서대로 저장한다.

    - 책마다 새 세션에서 BooksRepository.save_book_version으로 저장하고 커밋한다
      (tests/support/books.py의 save_and_commit). 같은 ID의 책은 저장할 때마다 새 버전이 되므로,
      normal_state_books()의 book_a는 버전이 둘이고 최신 버전이 2다.
    - 책 영역의 테이블에 SQL로 직접 넣지 않는다. 저장된 값의 모양이 저장소가 쓰는 것과 같아야 읽기의
      테스트가 뜻이 있다.
    - 저장한 뒤 그 책들의 모든 버전의 장면 ID를 SQL로 읽어 scene_ids에 담는다. external_id가 책과
      버전에 걸쳐 겹치면 이름으로 찾을 수 없으므로 ValueError를 올린다.
    """
    books = normal_state_books() if books is None else tuple(books)
    model_ids = await add_embedding_models(session_factory)
    for book in books:
        await save_and_commit(session_factory, book)
    async with session_factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT s.external_id, s.id FROM scenes s "
                    "JOIN book_versions v ON v.id = s.book_version_id "
                    "WHERE v.book_id = ANY(:book_ids)"
                ),
                {"book_ids": sorted({book.id for book in books})},
            )
        ).all()
    scene_ids: dict[str, UUID] = {}
    for row in rows:
        if row.external_id in scene_ids:
            raise ValueError(f"장면 ID {row.external_id}가 책과 버전에 걸쳐 겹친다.")
        scene_ids[row.external_id] = row.id
    return StoredBooks(model_ids=model_ids, scene_ids=scene_ids)


def store_normal_books(url: str, books: Sequence[BookToStore] | None = None) -> StoredBooks:
    """save_normal_books를 앱과 다른 엔진으로 부른다. TestClient로 경로를 부르는 동기 테스트가 쓴다.

    tests/support/books.py의 store_book과 같은 방식이다.
    """

    async def run() -> StoredBooks:
        engine = create_engine(url)
        try:
            return await save_normal_books(create_session_factory(engine), books)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@dataclass(frozen=True)
class StoredTracks:
    """save_normal_tracks가 돌려주는, 데이터베이스에 저장한 곡을 testcase.md의 이름으로 찾는 ID."""

    model_ids: Mapping[str, int]  # 모델의 이름 → embedding_models.id ("m4", "other4")
    segment_ids: Mapping[str, UUID]  # 현재 버전 구간의 external_id → track_segments.id ("a1" 등)


async def save_normal_tracks(
    session_factory: async_sessionmaker[AsyncSession],
    tracks: Sequence[TrackToStore] | None = None,
) -> StoredTracks:
    """m4와 other4를 넣고, tracks(넘기지 않으면 normal_state_tracks())를 저장하고 커밋한다.

    - 모델은 add_embedding_models로 넣는다. 이미 있으면 그대로 둔다.
    - 곡은 새 세션에서 MusicRepository.save_track_versions로 한 번에 저장하고 커밋한다
      (tests/support/music.py의 save_tracks_and_commit). 같은 ID의 곡은 저장할 때마다 새 버전이
      된다.
    - 음악 영역의 테이블에 SQL로 직접 넣지 않는다. 저장된 값의 모양이 저장소가 쓰는 것과 같아야
      검색의 테스트가 뜻이 있다. is_excluded를 바꾸는 것만 테스트가 SQL로 한다(D-62).
    - 저장한 뒤 그 곡들의 현재 버전(is_current)의 구간 ID를 SQL로 읽어 segment_ids에 담는다. 옛
      버전의 구간은 담지 않는다. external_id가 곡에 걸쳐 겹치면 이름으로 찾을 수 없으므로
      ValueError를 올린다.
    """
    tracks = normal_state_tracks() if tracks is None else tuple(tracks)
    model_ids = await add_embedding_models(session_factory)
    await save_tracks_and_commit(session_factory, tracks)
    async with session_factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT s.external_id, s.id FROM track_segments s "
                    "JOIN track_versions v ON v.id = s.track_version_id "
                    "WHERE v.is_current AND v.track_id = ANY(:track_ids)"
                ),
                {"track_ids": sorted({track.id for track in tracks})},
            )
        ).all()
    segment_ids: dict[str, UUID] = {}
    for row in rows:
        if row.external_id in segment_ids:
            raise ValueError(f"구간 ID {row.external_id}가 곡에 걸쳐 겹친다.")
        segment_ids[row.external_id] = row.id
    return StoredTracks(model_ids=model_ids, segment_ids=segment_ids)


def store_normal_tracks(url: str, tracks: Sequence[TrackToStore] | None = None) -> StoredTracks:
    """save_normal_tracks를 앱과 다른 엔진으로 부른다. TestClient로 경로를 부르는 테스트가 쓴다.

    store_normal_books와 같은 방식이다.
    """

    async def run() -> StoredTracks:
        engine = create_engine(url)
        try:
            return await save_normal_tracks(create_session_factory(engine), tracks)
        finally:
            await engine.dispose()

    return asyncio.run(run())


# testcase.md의 사용자 이름 → (ID, 이메일, google_sub). google_sub는 서로 다른 아무 값이다.
_NORMAL_USERS = {
    "reader": (READER_ID, "reader@example.com", "sub-reader"),
    "other": (OTHER_ID, "other@example.com", "sub-other"),
}


async def add_normal_users(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, UUID]:
    """testcase.md의 "정상 상태"의 두 사용자를 users에 SQL로 넣고 커밋한다.

    돌려주는 값은 {"reader": READER_ID, "other": OTHER_ID}다.

    reader는 ID가 READER_ID, 이메일이 reader@example.com이고, other는 ID가 OTHER_ID, 이메일이
    other@example.com이다. 이미 있는 ID는 넣지 않으므로 두 번 불러도 오류가 없고 같은 값이다. 허용
    목록(allowed_emails)과 로그인 상태는 넣지 않는다. 경로를 부르는 테스트가 필요할 때 더한다.
    """
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO users (id, email, google_sub) VALUES (:id, :email, :google_sub) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            [
                {"id": user_id, "email": email, "google_sub": google_sub}
                for user_id, email, google_sub in _NORMAL_USERS.values()
            ],
        )
        await session.commit()
    return {name: user_id for name, (user_id, _, _) in _NORMAL_USERS.items()}


# store_normal_logins가 만드는 로그인 상태의 수명. 설정값 LOGIN_SESSION_TTL_HOURS의
# 기본값(336시간)과 같다. 테스트가 도는 동안 만료되지 않으면 된다.
_LOGIN_TTL = timedelta(hours=336)


def store_normal_logins(url: str) -> dict[str, str]:
    """testcase.md의 "정상 상태"의 두 사용자가 관문을 지나게 만들고, 사람마다 쿠키 값을 돌려준다.

    돌려주는 값은 {"reader": 쿠키 값, "other": 쿠키 값}이다. store_normal_books와 같이 앱과 다른
    엔진으로 넣고 커밋하는 동기 함수이며, TestClient로 경로를 부르는 통합 테스트가 쓴다.

    - 사용자의 행은 add_normal_users로 넣는다. 그래서 ID는 READER_ID와 OTHER_ID다.
    - 그 뒤에 두 이메일을 allowed_emails에 user로 넣고 커밋한다. 이미 있는 이메일은 그대로 둔다.
    - 그 다음 트랜잭션에서 사람마다 login_sessions에 로그인 상태를 하나씩 넣는다. 관문은 허용 목록에
      들어간 시각보다 먼저 만든 로그인 상태를 거절하므로(app/core/gate.py), 허용 목록을 먼저
      커밋한다. 쿠키 값은 app/core/security.py의 new_token으로 만들고, 테이블에는 그 해시를
      넣는다(tests/books/test_router_integration.py의 add_login과 같다). 부를 때마다 새 쿠키 값이다.
    """

    async def run() -> dict[str, str]:
        engine = create_engine(url)
        try:
            session_factory = create_session_factory(engine)
            users = await add_normal_users(session_factory)
            emails = {name: _NORMAL_USERS[name][1] for name in users}
            async with session_factory() as session:
                await session.execute(
                    text(
                        "INSERT INTO allowed_emails (email, role) VALUES (:email, 'user') "
                        "ON CONFLICT (email) DO NOTHING"
                    ),
                    [{"email": email} for email in emails.values()],
                )
                await session.commit()
            tokens = {name: security.new_token() for name in users}
            async with session_factory() as session:
                await session.execute(
                    text(
                        "INSERT INTO login_sessions (token_hash, user_id, expires_at) "
                        "VALUES (:token_hash, :user_id, now() + :expires_in)"
                    ),
                    [
                        {
                            "token_hash": security.hash_token(tokens[name]),
                            "user_id": user_id,
                            "expires_in": _LOGIN_TTL,
                        }
                        for name, user_id in users.items()
                    ],
                )
                await session.commit()
            return tokens
        finally:
            await engine.dispose()

    return asyncio.run(run())
