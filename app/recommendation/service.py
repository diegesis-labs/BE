"""위치 알림의 규칙(E6 S6.4). 형식과 동작 순서는 docs/API.md 4.7절(POST …/position)에 있다.

화면에 보이는 문장의 범위를 받아, 지금 재생 중인 곡을 그대로 둘지(Keep) 새 후보 목록을 낼지(Play)를
정한다. 본문의 형식(400)은 경로가 먼저 가리며, notify는 그 뒤의 판단을 아래의 순서로 한다(ADR-072).

1. 책과 챕터. SceneReader.find_scenes로 그 책의 최신 버전에서 챕터의 문장 범위와, 보이는 범위와
   겹치는 장면을 한 번에 읽는다. 저장소가 None으로 알리면 NOT_FOUND(404)다. 요청의 값은 이보다 먼저
   검사하지 않고 그대로 넘긴다. 0, 음수, 아주 큰 챕터 번호도 "그런 챕터가 없다"는 판단을 저장소가
   한다(ADR-054). 그래서 없는 책이나 없는 챕터에 뒤바뀐 범위를 보낸 요청도 404다.
2. 범위. 돌려받은 챕터의 문장 범위(두 경계 포함)로 요청의 두 값을 가린다. 범위는 책 전체가 아니라
   그 챕터의 것이다. 범위 밖인 필드마다 first_sentence_idx, last_sentence_idx의 순서로 항목을 하나씩
   담고, 두 값이 모두 범위 안인데 순서만 뒤바뀌었으면 last_sentence_idx의 항목 하나를 담는다. 오류는
   app/core/errors.py의 range_validation_error로만 만든다. 그래야 형식 검사의 400과 모양이 같다
   (API.md 2.3절, E6 S6.2).
3. 장면 선택. 겹치는 장면 가운데 하나를 scene_choice.choose_scene으로 고른다. 고를 장면이 없으면
   곡을 바꿀 근거가 없으므로 다른 포트를 부르지 않고 Keep이다(ADR-072).
4. 재생 중인 후보의 장면. current_recommendation_id가 있으면 그 선곡 ID와 알린 사용자로
   RecommendationStore.find_scene_id를 부른다. 그 장면이 3에서 고른 장면과 같으면 Keep이다.
   재생 중인 후보의 장면이 화면에 걸쳐 있기만 한 것으로는 Keep이 아니다. 저장소가 None으로
   알리면(없는 선곡 ID, 다른 사용자의 선곡 ID) 재생 중인 곡이 없는 것과 똑같이 다루며 오류를 올리지
   않는다. 옛 버전의 장면을 가리키는 기록은 고른 장면과 ID가 다르므로 Keep이 아니다.
5. 새 후보 목록. 그 밖의 경우는 _play가 맡는다.

지키는 것:

- 포트 넷(SceneReader, VectorSearch, RecommendationStore, ObjectStorage)에만 기댄다. app/에서는
  app/core/와 같은 폴더의 순수 함수 모듈 scene_choice만 import하며, SQLAlchemy, FastAPI, 다른 기능
  폴더, app/adapters/, 이 폴더의 repository와 models를 모른다. 가짜 포트로 데이터베이스 없이
  시험하기 위해서다(ADR-070). 책 정보를 읽는 BookReader와 읽은 위치의 ReadingProgressStore는 받지
  않는다. 위치 알림은 읽은 위치를 읽거나 쓰지 않는다(ADR-072).
- 포트의 기능마다 한 요청에 한 번까지만 부른다. 그래서 Keep인 요청이 보내는 SQL은 두 문장 이하다
  (E6 "못 박을 것").
- Keep인 요청은 임베딩 모델을 찾지 않고, 장면의 벡터를 읽지 않으며, 벡터를 검색하지 않고, 음원
  주소를 서명하지 않고, 선곡 기록을 저장하지 않는다.
- 상태를 담아 두지 않는다. 직전에 어느 장면의 곡을 냈는지 기억하지 않으며, 판단에 쓰는 것은 요청과
  선곡 기록뿐이다. 서버는 여러 프로세스로 돌 수 있다.
- 스트리밍 서비스의 이름을 모른다. 지정 곡은 쌍(StreamingTrackRef)으로만 다룬다(ADR-075).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.core.errors import NOT_FOUND, FieldProblem, range_validation_error
from app.core.ports import (
    ChapterScenes,
    MentionedTrack,
    ObjectStorage,
    RecommendationStore,
    SceneReader,
    SceneSpan,
    StreamingTrackRef,
    VectorSearch,
)
from app.recommendation.scene_choice import choose_scene


@dataclass(frozen=True)
class PositionNotice:
    """위치 알림 하나. 보이는 첫 문장과 마지막 문장의 문장 인덱스와, 재생 중인 후보의 선곡 ID.

    current_recommendation_id는 재생 중인 곡이 없으면 None이다. 형식은 경로가 이미 검사했다.
    """

    chapter_no: int
    first_sentence_idx: int
    last_sentence_idx: int
    current_recommendation_id: UUID | None


@dataclass(frozen=True)
class CandidateSegment:
    """임베딩 후보의 구간이 곡 안에서 시작하고 끝나는 위치(밀리초)."""

    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Candidate:
    """새 후보 목록에 담는 후보 하나(API.md 4.7절).

    뽑힌 이유와 관계없이 같은 필드를 가지며, 해당하지 않는 필드는 None이다. 지정 곡 후보는 refs에 그
    곡을 가리키는 쌍을 담고, 임베딩 후보는 refs가 빈 튜플이다. liked는 이 Epic에서 언제나 False다
    (ADR-069, ADR-072).
    """

    recommendation_id: UUID
    selection_reason: Literal["designated", "embedding"]
    track_id: str | None
    title: str
    artist: str | None
    refs: tuple[StreamingTrackRef, ...]
    audio_url: str | None
    audio_url_expires_at: datetime | None
    duration_ms: int | None
    segment: CandidateSegment | None
    license: str | None
    attribution: str | None
    liked: bool


@dataclass(frozen=True)
class Keep:
    """지금 재생 중인 곡을 그대로 둔다. 재생 중인 곡이 없으면 아무것도 틀지 않는다."""


@dataclass(frozen=True)
class Play:
    """새 후보 목록. 후보가 하나도 없으면 빈 튜플이다."""

    candidates: tuple[Candidate, ...]


PositionResult = Keep | Play


class EmbeddingModelNotRegisteredError(Exception):
    """이 요청에 쓸 임베딩 모델이 embedding_models에 등록되어 있지 않다."""


def designated_tracks(mentioned: Sequence[MentionedTrack]) -> tuple[MentionedTrack, ...]:
    """언급된 곡 가운데 지정 곡 후보가 되는 곡을 받은 순서 그대로 돌려준다."""
    raise NotImplementedError


class PositionService:
    def __init__(
        self,
        *,
        scenes: SceneReader,
        search: VectorSearch,
        store: RecommendationStore,
        storage: ObjectStorage,
        default_embedding_model: str,
        top_k: int,
    ) -> None:
        self._scenes = scenes
        self._search = search
        self._store = store
        self._storage = storage
        self._default_embedding_model = default_embedding_model
        self._top_k = top_k

    async def notify(self, book_id: str, user_id: UUID, notice: PositionNotice) -> PositionResult:
        """user_id의 사용자가 book_id의 책에서 보낸 위치 알림에, 곡을 어떻게 할지를 돌려준다.

        그런 책이 없거나 최신 버전에 그 챕터가 없으면 NOT_FOUND를, 보이는 범위가 그 챕터의 범위를
        벗어나거나 순서가 뒤바뀌었으면 400 VALIDATION_ERROR를 올린다.
        """
        first, last = notice.first_sentence_idx, notice.last_sentence_idx
        chapter = await self._scenes.find_scenes(book_id, notice.chapter_no, first, last)
        if chapter is None:
            raise NOT_FOUND.error()
        problems = _range_problems(chapter, first, last)
        if problems:
            raise range_validation_error(*problems)
        scene = choose_scene(chapter.scenes, first, last)
        if scene is None:
            return Keep()
        if await self._playing_scene_id(notice.current_recommendation_id, user_id) == scene.id:
            return Keep()
        return await self._play(scene, user_id)

    async def _playing_scene_id(self, recommendation_id: UUID | None, user_id: UUID) -> UUID | None:
        """재생 중인 후보가 그 사용자에게 나온 장면의 ID. 재생 중인 곡이 없거나 기록이 없으면 None.

        선곡 ID와 사용자를 함께 넘겨 찾으므로, 없는 선곡 ID와 다른 사용자의 선곡 ID가 구별되지
        않는다.
        """
        if recommendation_id is None:
            return None
        return await self._store.find_scene_id(recommendation_id, user_id)

    async def _play(self, scene: SceneSpan, user_id: UUID) -> Play:
        """고른 장면(scene)의 새 후보 목록을 user_id의 사용자에게 내는 자리.

        임베딩 모델 찾기, 지정 곡 후보, 벡터 검색, 서명, 선곡 기록의 저장은 아직 이 자리에 없으며,
        지금은 빈 후보 목록을 돌려준다.
        """
        return Play(candidates=())


def _range_problems(chapter: ChapterScenes, first: int, last: int) -> list[FieldProblem]:
    """보이는 범위(first~last)가 챕터의 문장 범위에서 어긋난 점. 어긋나지 않으면 빈 목록이다.

    챕터의 첫 문장 인덱스와 마지막 문장 인덱스는 범위에 든다. 범위 밖인 필드마다 항목 하나를
    first_sentence_idx, last_sentence_idx의 순서로 담는다. 순서가 뒤바뀌었다는 항목은 두 값이 모두
    범위 안일 때에만 담는다.
    """
    low, high = chapter.first_sentence_idx, chapter.last_sentence_idx
    outside = f"챕터의 문장 인덱스 범위({low}~{high}) 밖의 값입니다"
    problems: list[FieldProblem] = []
    if not low <= first <= high:
        problems.append(FieldProblem("first_sentence_idx", f"{outside}: {first}"))
    if not low <= last <= high:
        problems.append(FieldProblem("last_sentence_idx", f"{outside}: {last}"))
    if not problems and first > last:
        problems.append(
            FieldProblem(
                "last_sentence_idx",
                f"first_sentence_idx({first})보다 작은 값입니다: {last}",
            )
        )
    return problems
