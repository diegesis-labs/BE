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
5. 새 후보 목록. 그 밖의 경우는 _play가 아래의 순서로 고른 장면의 후보 목록을 만든다(API.md 4.7절의
   그림, ADR-072).
   1. 임베딩 모델. 이 요청에 쓸 모델의 이름을 _embedding_model_name 한 곳에서 정하고, 그 ID를
      RecommendationStore.find_embedding_model_id로 찾는다. 등록되어 있지 않으면
      EmbeddingModelNotRegisteredError를 올린다. 운영의 설정이 틀린 것이므로 공통 에러 처리가 스택과
      함께 로그에 남기고 500 INTERNAL_ERROR로 응답한다. 지정 곡 후보가 있는 장면이어도 같다.
   2. 지정 곡 후보. 고른 장면의 언급된 곡 가운데 designated_tracks가 고른 곡이며, 묶음에 적힌
      순서대로 목록의 맨 앞에 둔다(ADR-069, D-70).
   3. 장면의 벡터. SceneReader.get_scene_vector로 읽는다. 없으면 검색하지 않고 임베딩 후보는 0개다.
   4. 벡터 검색. VectorSearch.search_segments에 그 벡터와 모델과 설정값의 k를 넘긴다. 지정 곡 후보는
      k에 세지 않는다. 돌려받은 구간은 그 순서 그대로 임베딩 후보가 되며, 섞거나 한 곡의 구간을
      하나로 줄이지 않는다(ADR-020).
   5. 상태 읽기. 후보가 하나 이상이면 ReactionStateReader.find_reaction_states를 한 번 불러, 임베딩
      후보의 곡과 구간, 지정 곡 후보의 쌍 가운데 그 사용자가 좋아요하고 싫어요한 상태인 것을 읽는다.
      후보가 하나도 없으면 읽지 않는다. 읽은 상태로 후보의 liked와 disliked를 채운다. 임베딩 후보는
      곡의 좋아요와 구간의 싫어요이고, 지정 곡 후보는 그 쌍 가운데 하나라도 좋아요한 쌍, 싫어요한
      쌍에 있는지다(API.md 4.7절의 track 표, ADR-077, ADR-078). 상태는 표시에만 쓰며, 후보의 목록과
      순서, 검색에 넘기는 값, 지정 곡 후보, 저장에 넘기는 후보는 상태와 관계없다(D-75).
   6. 서명. 구간마다 그 순서로 ObjectStorage.sign_get_url을 부르고, 받은 주소와 만료 시각을 고치지
      않고 그 후보에 담는다. 한 곡의 두 구간도 따로 서명한다.
   7. 저장. 모든 서명이 끝난 뒤에, 후보가 하나 이상이면 응답에 담는 순서 그대로
      RecommendationStore.save_candidates를 한 번 부르고, 돌려받은 선곡 ID를 같은 자리의 후보에
      붙인다. 지정 곡의 후보도 같은 호출에 넘기므로 그 기록에도 모델이 남는다(ADR-071). 후보가
      하나도 없으면 저장하지 않고 빈 후보 목록의 Play다. 상태 읽기, 서명, 저장이 던진 예외는 잡지
      않는다. 그래서 기록은 모두 남거나 하나도 남지 않는다(ADR-072).
6. 로그. Keep이나 Play로 끝나면 한 줄을 남긴다. 책 ID, 사용자 ID, 응답의 종류, 고른 장면의 ID(겹치는
   장면이 없었으면 없었다는 것)이고, Play이면 뽑힌 이유별 후보의 수와 임베딩 모델의 이름을 더한다.
   곡의 제목과 아티스트, 서명된 주소, 음원의 키, 지정 곡의 곡 ID는 로그에도 예외의 문구에도 남기지
   않는다(E6 "못 박을 것"). 좋아요와 싫어요의 수도 남기지 않는다(E7 "못 박을 것").

지키는 것:

- 포트 다섯(SceneReader, VectorSearch, RecommendationStore, ObjectStorage, ReactionStateReader)에만
  기댄다. app/에서는 app/core/와 같은 폴더의 순수 함수 모듈 scene_choice만 import하며, SQLAlchemy,
  FastAPI, 다른 기능 폴더(app/playback/ 포함), app/adapters/, 이 폴더의 repository와 models를
  모른다. 가짜 포트로 데이터베이스 없이 시험하기 위해서다(ADR-070, ADR-078). 책 정보를 읽는
  BookReader와 읽은 위치의 ReadingProgressStore는 받지 않는다. 위치 알림은 읽은 위치를 읽거나 쓰지
  않는다(ADR-072).
- 포트의 기능마다 한 요청에 한 번까지만 부른다. 상태 읽기도 후보마다가 아니라 한 번이다. 서명만
  임베딩 후보의 수만큼 부르며, 서명은 네트워크에 요청하지 않는 동기 함수라 그대로 부른다. 그래서
  Keep인 요청이 보내는 SQL은 두 문장 이하이고 Play인 요청은 일곱 문장 이하이며, 그 수는 장면과
  구간의 수, k, 상태 테이블의 행 수와 상관없다(E6, E7 "못 박을 것", ADR-078).
- Keep인 요청은 임베딩 모델을 찾지 않고, 장면의 벡터를 읽지 않으며, 벡터를 검색하지 않고, 상태를
  읽지 않고, 음원 주소를 서명하지 않고, 선곡 기록을 저장하지 않는다.
- 상태를 담아 두지 않는다. 직전에 어느 장면의 곡을 냈는지 기억하지 않으며, 판단에 쓰는 것은 요청과
  선곡 기록뿐이다. 서버는 여러 프로세스로 돌 수 있다. 임베딩 모델의 ID와 서명된 주소도 담아 두지
  않고 Play를 낼 때마다 찾고 서명한다.
- 스트리밍 서비스의 이름을 모른다. 지정 곡은 쌍(StreamingTrackRef)으로만 다루고, 쌍을 값으로만
  견주며, 등록표를 쓰지 않는다. 상태를 읽을 때에도 쌍을 그대로 넘기고 돌려받은 쌍과 견준다. 쌍을
  응답의 필드와 선곡 기록의 열로 옮기는 일은 응답 형식과 저장소가 한다(ADR-075). 사용자가 스트리밍
  서비스를 연결했는지도 보지 않으며, 지정 곡 후보는 모든 사용자에게 똑같이 낸다(ADR-069).
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.core.errors import NOT_FOUND, FieldProblem, range_validation_error
from app.core.ports import (
    CandidateToStore,
    ChapterScenes,
    DesignatedCandidate,
    EmbeddingCandidate,
    MentionedTrack,
    ObjectStorage,
    ReactionStateReader,
    ReactionStates,
    RecommendationStore,
    SceneReader,
    SceneSpan,
    SegmentMatch,
    SignedUrl,
    StreamingTrackRef,
    VectorSearch,
)
from app.recommendation.scene_choice import choose_scene

logger = logging.getLogger(__name__)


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
    곡을 가리키는 쌍을 담고, 임베딩 후보는 refs가 빈 튜플이다(ADR-069). liked와 disliked는 후보를
    만든 순간의 그 사용자의 상태다. 임베딩 후보는 그 곡의 좋아요와 그 구간의 싫어요이고, 지정 곡
    후보는 그 쌍 가운데 하나라도 좋아요한 상태인지와 싫어요한 상태인지다(API.md 4.7절의 track 표,
    ADR-077, ADR-078).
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
    disliked: bool


@dataclass(frozen=True)
class Keep:
    """지금 재생 중인 곡을 그대로 둔다. 재생 중인 곡이 없으면 아무것도 틀지 않는다."""


@dataclass(frozen=True)
class Play:
    """새 후보 목록. 후보가 하나도 없으면 빈 튜플이다."""

    candidates: tuple[Candidate, ...]


PositionResult = Keep | Play


class EmbeddingModelNotRegisteredError(Exception):
    """이 요청에 쓸 임베딩 모델이 embedding_models에 등록되어 있지 않다.

    운영의 설정(DEFAULT_EMBEDDING_MODEL)이 틀린 것이다. 공통 오류 형식으로 바꾸지 않으므로, 공통
    에러 처리가 스택과 함께 로그에 남기고 500 INTERNAL_ERROR로 응답한다(ADR-072). 문구에는 모델의
    이름만 담는다.
    """

    def __init__(self, name: str) -> None:
        super().__init__(f"등록되지 않은 임베딩 모델입니다: {name}")


def designated_tracks(mentioned: Sequence[MentionedTrack]) -> tuple[MentionedTrack, ...]:
    """언급된 곡 가운데 지정 곡 후보가 되는 곡을 받은 순서 그대로 돌려준다(ADR-069, D-70).

    - 쌍이 하나라도 있는 곡만 후보가 된다.
    - 곡의 쌍 가운데 하나라도 이미 후보로 둔 곡들의 쌍과 같으면(서비스와 곡 ID가 모두 같으면) 그
      곡을 뺀다. 견주는 대상은 후보로 둔 곡의 쌍뿐이며, 빠진 곡의 쌍은 뒤의 곡을 빼는 데 쓰지
      않는다.
    - 순수 함수다. 받은 값을 바꾸지 않고 받은 곡 객체를 그대로 돌려준다. 서비스의 이름을 보지 않고
      쌍을 값으로만 견준다.
    """
    chosen: list[MentionedTrack] = []
    taken: set[StreamingTrackRef] = set()
    for track in mentioned:
        if not track.refs or not taken.isdisjoint(track.refs):
            continue
        chosen.append(track)
        taken.update(track.refs)
    return tuple(chosen)


class PositionService:
    def __init__(
        self,
        *,
        scenes: SceneReader,
        search: VectorSearch,
        store: RecommendationStore,
        storage: ObjectStorage,
        reactions: ReactionStateReader,
        default_embedding_model: str,
        top_k: int,
    ) -> None:
        self._scenes = scenes
        self._search = search
        self._store = store
        self._storage = storage
        self._reactions = reactions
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
            logger.info(
                "위치 알림: 책 %s, 사용자 %s, 응답 keep, 겹치는 장면 없음", book_id, user_id
            )
            return Keep()
        if await self._playing_scene_id(notice.current_recommendation_id, user_id) == scene.id:
            logger.info(
                "위치 알림: 책 %s, 사용자 %s, 응답 keep, 장면 %s(재생 중인 후보의 장면)",
                book_id,
                user_id,
                scene.id,
            )
            return Keep()
        return await self._play(book_id, scene, user_id)

    async def _playing_scene_id(self, recommendation_id: UUID | None, user_id: UUID) -> UUID | None:
        """재생 중인 후보가 그 사용자에게 나온 장면의 ID. 재생 중인 곡이 없거나 기록이 없으면 None.

        선곡 ID와 사용자를 함께 넘겨 찾으므로, 없는 선곡 ID와 다른 사용자의 선곡 ID가 구별되지
        않는다.
        """
        if recommendation_id is None:
            return None
        return await self._store.find_scene_id(recommendation_id, user_id)

    def _embedding_model_name(self) -> str:
        """이 요청에 쓸 임베딩 모델의 이름. 지금은 모든 사용자에게 설정값의 모델이다.

        어느 모델을 쓸지는 이 메서드 한 곳에서만 정한다. 사용자의 선곡 설정이 생기면 이곳만 바꾼다
        (ADR-072).
        """
        return self._default_embedding_model

    async def _play(self, book_id: str, scene: SceneSpan, user_id: UUID) -> Play:
        """고른 장면(scene)의 새 후보 목록을 user_id의 사용자에게 낸다. 순서는 머리말의 5다."""
        model_name = self._embedding_model_name()
        model_id = await self._store.find_embedding_model_id(model_name)
        if model_id is None:
            raise EmbeddingModelNotRegisteredError(model_name)

        designated = designated_tracks(scene.mentioned_tracks)
        matches = await self._embedding_matches(scene, model_id)
        # 상태는 후보를 모두 정한 뒤에, 서명과 저장보다 먼저 읽는다. 실패하면 예외가 그대로 올라가고
        # 서명도 저장도 하지 않는다.
        states = await self._reaction_states(user_id, designated, matches)
        # 서명은 모두 저장보다 먼저 한다. 실패하면 예외가 그대로 올라가고 저장하지 않는다.
        urls = [self._storage.sign_get_url(match.audio_key) for match in matches]

        to_store: list[CandidateToStore] = []
        builders: list[Callable[[UUID], Candidate]] = []
        for track in designated:
            to_store.append(DesignatedCandidate(refs=track.refs))
            builders.append(_designated_builder(track, states))
        for match, url in zip(matches, urls, strict=True):
            to_store.append(
                EmbeddingCandidate(
                    track_id=match.track_id,
                    segment_id=match.segment_id,
                    similarity=match.similarity,
                )
            )
            builders.append(_embedding_builder(match, url, states))

        recommendation_ids: list[UUID] = []
        if to_store:
            recommendation_ids = await self._store.save_candidates(
                user_id=user_id,
                scene_id=scene.id,
                embedding_model_id=model_id,
                candidates=to_store,
            )
        candidates = tuple(
            build(recommendation_id)
            for build, recommendation_id in zip(builders, recommendation_ids, strict=True)
        )
        logger.info(
            "위치 알림: 책 %s, 사용자 %s, 응답 play, 장면 %s, 지정 곡 후보 %d개, 임베딩 후보 %d개, "
            "임베딩 모델 %s",
            book_id,
            user_id,
            scene.id,
            len(designated),
            len(matches),
            model_name,
        )
        return Play(candidates=candidates)

    async def _reaction_states(
        self,
        user_id: UUID,
        designated: Sequence[MentionedTrack],
        matches: Sequence[SegmentMatch],
    ) -> ReactionStates:
        """새 후보 목록의 후보들에 대한 user_id의 사용자의 좋아요와 싫어요 상태(ADR-077, ADR-078).

        ReactionStateReader.find_reaction_states를 한 번만 부른다. 곡과 구간은 임베딩 후보의 것이고,
        쌍은 지정 곡 후보의 쌍 전부다. 후보가 하나도 없으면 부르지 않고 빈 상태다. 읽기의 예외를
        잡지 않는다(ADR-072).
        """
        if not designated and not matches:
            return ReactionStates()
        return await self._reactions.find_reaction_states(
            user_id,
            track_ids=[match.track_id for match in matches],
            segment_ids=[match.segment_id for match in matches],
            refs=[ref for track in designated for ref in track.refs],
        )

    async def _embedding_matches(self, scene: SceneSpan, model_id: int) -> list[SegmentMatch]:
        """장면의 벡터와 가까운 구간(검색이 돌려준 순서 그대로). 벡터가 없으면 빈 목록이다."""
        vector = await self._scenes.get_scene_vector(scene.id, model_id)
        if vector is None:
            return []
        return await self._search.search_segments(vector, model_id, self._top_k)


def _designated_builder(
    track: MentionedTrack, states: ReactionStates
) -> Callable[[UUID], Candidate]:
    """선곡 ID를 받아 언급된 곡 track의 지정 곡 후보를 만드는 함수.

    제목과 아티스트는 묶음에 적힌 값이고, refs는 그 곡의 쌍 전부(받은 순서)다. 우리 음악 목록의 곡이
    아니므로 곡 ID, 음원 주소, 길이, 구간, 라이선스, 저작자 표기가 없다(ADR-069). liked와 disliked는
    그 곡의 쌍 가운데 하나라도 좋아요한 쌍, 싫어요한 쌍에 있는지다. 쌍을 값으로만 견주며, 우리 곡의
    상태는 보지 않는다(API.md 4.7절의 track 표, ADR-078).
    """
    liked = not states.liked_refs.isdisjoint(track.refs)
    disliked = not states.disliked_refs.isdisjoint(track.refs)

    def build(recommendation_id: UUID) -> Candidate:
        return Candidate(
            recommendation_id=recommendation_id,
            selection_reason="designated",
            track_id=None,
            title=track.title,
            artist=track.artist,
            refs=track.refs,
            audio_url=None,
            audio_url_expires_at=None,
            duration_ms=None,
            segment=None,
            license=None,
            attribution=None,
            liked=liked,
            disliked=disliked,
        )

    return build


def _embedding_builder(
    match: SegmentMatch, url: SignedUrl, states: ReactionStates
) -> Callable[[UUID], Candidate]:
    """선곡 ID를 받아 검색이 찾은 구간 match의 임베딩 후보를 만드는 함수.

    곡의 정보는 검색이 돌려준 그 구간의 곡의 값이고, 주소와 만료 시각은 저장소가 그 구간을 위해
    서명한 값 그대로다. liked는 그 곡이 좋아요한 곡에, disliked는 그 구간이 싫어요한 구간에
    있는지다. 좋아요는 곡에, 싫어요는 구간에 달리며, 지정 곡의 상태는 보지 않는다(API.md 4.7절의
    track 표, ADR-022, ADR-077).
    """
    liked = match.track_id in states.liked_track_ids
    disliked = match.segment_id in states.disliked_segment_ids

    def build(recommendation_id: UUID) -> Candidate:
        return Candidate(
            recommendation_id=recommendation_id,
            selection_reason="embedding",
            track_id=match.track_id,
            title=match.title,
            artist=match.artist,
            refs=(),
            audio_url=url.url,
            audio_url_expires_at=url.expires_at,
            duration_ms=match.duration_ms,
            segment=CandidateSegment(start_ms=match.start_ms, end_ms=match.end_ms),
            license=match.license,
            attribution=match.attribution,
            liked=liked,
            disliked=disliked,
        )

    return build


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
