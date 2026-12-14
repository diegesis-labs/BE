"""위치 알림 service(app/recommendation/service.py)의 새 후보 목록(play)과 지정 곡 후보(E6 S6.4).

docs/backlog/epic-6/testcase.md의 TC-6.4.19 ~ TC-6.4.27, TC-6.4.17과 TC-6.4.18 가운데 후보의 내용과
저장에 관한 단언, 그리고 TC-6.4.35 가운데 service가 남기는 로그를 확인한다. 계약은 docs/API.md
4.7절(POST …/position)이고, 후보의 순서와 형식은 ADR-020, ADR-069, D-70, 서명과 기록의 순서와 임베딩
모델은 ADR-072, 선곡 기록에 남기는 것은 ADR-071, 쌍으로만 다루는 것은 ADR-075가 정한다.

- step 16의 테스트(test_service_keep.py)와 같은 방법으로, "정상 상태"를 담은 가짜 셋
  (tests/support/recommendation.py의 normal_fakes)과 가짜 ObjectStorage(tests/support/music.py)를
  끼운다. 네 가짜는 한 목록(calls)에 받은 호출을 부른 순서대로 남긴다.
- 후보는 testcase.md "정상 상태"의 값으로 적은 Candidate와 통째로 견준다. 선곡 ID는 가짜 저장소가
  돌려준 값(issued)이다. 주소를 글자 그대로 견주는 케이스는 가짜 ObjectStorage에 주소와 만료
  시각을 정해 준다(signed). 만료 시각은 주소마다 다르게 두어, service가 만료 시각을 따로 계산하거나
  한 주소를 여러 후보에 함께 쓰면 드러나게 한다.
- keep과 오류의 단언은 test_service_keep.py가 맡는다. 이 파일은 그 파일을 고치지 않는다.
"""

import dataclasses
import logging
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import pytest

from app.core.errors import AppError
from app.core.ports import (
    BookToStore,
    DesignatedCandidate,
    EmbeddingCandidate,
    MentionedTrack,
    ObjectStorageError,
    SignedUrl,
    StreamingTrackRef,
    TrackToStore,
)
from app.recommendation.service import (
    Candidate,
    CandidateSegment,
    EmbeddingModelNotRegisteredError,
    Keep,
    Play,
    PositionNotice,
    PositionResult,
    PositionService,
    designated_tracks,
)
from tests.support.imports import imported_modules
from tests.support.music import FakeObjectStorage
from tests.support.playback import FakeReactionStateReader
from tests.support.recommendation import (
    BOOK_A,
    BOOK_B,
    M4,
    OTHER_ID,
    READER_ID,
    NormalFakes,
    normal_fakes,
    normal_state_books,
    normal_state_tracks,
    replace_scene,
)
from tests.support.streaming import ID1, ID2, add_fake_service, fake_ref

SERVICE_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "service.py"
SCENE_CHOICE_PATH = SERVICE_PATH.parent / "scene_choice.py"
SERVICE_LOGGER = "app.recommendation.service"

TOP_K = 10
NONE_MODEL = "none-model"  # embedding_models에 등록되지 않은 이름
# 가짜 저장소에 기록이 없는 선곡 ID.
UNKNOWN_RECOMMENDATION_ID = UUID("9e8d7c6b-5a49-4382-a716-5544332211ff")
# 선곡 ID를 빼고 후보를 견줄 때 대신 넣는 값.
NO_ID = UUID(int=0)

# s1과 s2의 m4 벡터(testcase.md "정상 상태").
S1_VECTOR = (1.0, 0.0, 0.0, 0.0)
S2_VECTOR = (0.0, 1.0, 0.0, 0.0)


# --- 정상 상태의 값 ----------------------------------------------------------------------------


@dataclass(frozen=True)
class TrackInfo:
    """testcase.md "정상 상태"의 곡 하나의 정보."""

    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    audio_key: str


TRACKS = {
    "track_a": TrackInfo(
        title="Quiet Streets",
        artist="Example Artist",
        duration_ms=180000,
        license="CC-BY-4.0",
        attribution="Quiet Streets by Example Artist, CC BY 4.0",
        audio_key="audio/track_a.mp3",
    ),
    "track_b": TrackInfo(
        title="Moonlight Sonata",
        artist="Example Pianist",
        duration_ms=240000,
        license="CC-PDM-1.0",
        attribution="Moonlight Sonata, performed by Example Pianist",
        audio_key="audio/track_b.mp3",
    ),
}
# 구간 → (곡 ID, 시작, 끝)
SEGMENTS = {
    "a1": ("track_a", 0, 40000),
    "a2": ("track_a", 40000, 95000),
    "b1": ("track_b", 10000, 70000),
}

# 가짜 ObjectStorage에 정해 주는 서명된 주소. 키와 순번이 든 주소이며, 만료 시각도 주소마다 다르다.
SIGNED_AT = datetime(2026, 12, 6, 7, 0, 0, tzinfo=UTC)


def signed(key: str, no: int) -> SignedUrl:
    return SignedUrl(
        url=f"https://signed.example/{key}?sig={no}",
        expires_at=SIGNED_AT + timedelta(minutes=no),
    )


# s1의 임베딩 후보 a1, a2, b1과 s2의 임베딩 후보 b1, a2, a1의 순서로 서명된다.
S1_SIGNED = (
    signed("audio/track_a.mp3", 1),
    signed("audio/track_a.mp3", 2),
    signed("audio/track_b.mp3", 3),
)
S2_SIGNED = (
    signed("audio/track_b.mp3", 1),
    signed("audio/track_a.mp3", 2),
    signed("audio/track_a.mp3", 3),
)


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def embedding(recommendation_id: UUID, segment: str, url: SignedUrl) -> Candidate:
    """구간 segment의 임베딩 후보. 곡의 정보는 testcase.md "정상 상태"의 값이다."""
    track_id, start_ms, end_ms = SEGMENTS[segment]
    track = TRACKS[track_id]
    return Candidate(
        recommendation_id=recommendation_id,
        selection_reason="embedding",
        track_id=track_id,
        title=track.title,
        artist=track.artist,
        refs=(),
        audio_url=url.url,
        audio_url_expires_at=url.expires_at,
        duration_ms=track.duration_ms,
        segment=CandidateSegment(start_ms=start_ms, end_ms=end_ms),
        license=track.license,
        attribution=track.attribution,
        liked=False,
        disliked=False,
    )


def designated(
    recommendation_id: UUID, title: str, artist: str | None, refs: tuple[StreamingTrackRef, ...]
) -> Candidate:
    """지정 곡 후보. 곡 ID, 음원 주소, 만료 시각, 길이, 구간, 라이선스, 저작자 표기가 없다."""
    return Candidate(
        recommendation_id=recommendation_id,
        selection_reason="designated",
        track_id=None,
        title=title,
        artist=artist,
        refs=refs,
        audio_url=None,
        audio_url_expires_at=None,
        duration_ms=None,
        segment=None,
        license=None,
        attribution=None,
        liked=False,
        disliked=False,
    )


def s1_embeddings(ids: Sequence[UUID], urls: Sequence[SignedUrl] = S1_SIGNED) -> list[Candidate]:
    """s1의 임베딩 후보 a1, a2, b1(유사도 1.0, 0.6, 0.0의 순서)."""
    return [
        embedding(rid, segment, url)
        for rid, segment, url in zip(ids, ("a1", "a2", "b1"), urls, strict=True)
    ]


def s2_embeddings(ids: Sequence[UUID], urls: Sequence[SignedUrl] = S2_SIGNED) -> list[Candidate]:
    """s2의 임베딩 후보 b1, a2, a1(유사도 1.0, 0.8, 0.0의 순서). k가 3보다 작으면 앞에서부터."""
    return [
        embedding(rid, segment, url)
        for rid, segment, url in zip(ids, ("b1", "a2", "a1")[: len(ids)], urls, strict=True)
    ]


def s2_designated(ids: Sequence[UUID]) -> list[Candidate]:
    """s2의 지정 곡 후보 Song A(ID1), Song C(ID2). 쌍이 없는 Song B는 후보가 아니다."""
    song_a, song_c = ids
    return [
        designated(song_a, "Song A", "Artist A", (spotify(ID1),)),
        designated(song_c, "Song C", "Artist C", (spotify(ID2),)),
    ]


def s2_candidates(ids: Sequence[UUID]) -> tuple[Candidate, ...]:
    """s2의 후보 다섯(TC-6.4.20). ids는 다섯이다."""
    return (*s2_designated(ids[:2]), *s2_embeddings(ids[2:]))


# --- 도우미 ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Env:
    """service 하나와 그것에 끼운 네 가짜."""

    service: PositionService
    fakes: NormalFakes
    storage: FakeObjectStorage
    calls: list[tuple[object, ...]]  # 네 가짜가 함께 남기는 기록


def make_env(
    *,
    books: Sequence[BookToStore] | None = None,
    tracks: Sequence[TrackToStore] | None = None,
    model: str = M4,
    top_k: int = TOP_K,
    signed: Sequence[SignedUrl] | None = None,
    sign_error_at: tuple[int, ObjectStorageError] | None = None,
) -> Env:
    """정상 상태(또는 books, tracks로 한 곳을 바꾼 상태)를 담은 가짜 넷을 끼운 service.

    가짜 ObjectStorage는 세 가짜와 같은 목록에 호출을 남긴다. 그래서 calls 하나로 서명과 저장의
    앞뒤를 본다.
    """
    fakes = normal_fakes(books=books, tracks=tracks)
    storage = FakeObjectStorage(signed=signed, sign_error_at=sign_error_at, calls=fakes.calls)
    service = PositionService(
        scenes=fakes.scenes,
        search=fakes.search,
        store=fakes.store,
        storage=storage,
        # 상태 읽기의 가짜는 calls와 따로 기록한다. 이 파일이 견주는 호출의 목록은 E6의 것 그대로다.
        reactions=FakeReactionStateReader(),
        default_embedding_model=model,
        top_k=top_k,
    )
    return Env(service=service, fakes=fakes, storage=storage, calls=fakes.calls)


def notice(chapter_no: int, first: int, last: int, current: UUID | None = None) -> PositionNotice:
    return PositionNotice(
        chapter_no=chapter_no,
        first_sentence_idx=first,
        last_sentence_idx=last,
        current_recommendation_id=current,
    )


def candidates_of(result: PositionResult) -> tuple[Candidate, ...]:
    assert isinstance(result, Play), result
    return result.candidates


def last_ids(env: Env) -> tuple[UUID, ...]:
    """가짜 저장소가 마지막 저장에 돌려준 선곡 ID."""
    assert env.fakes.store.issued, "저장이 불리지 않았다"
    return env.fakes.store.issued[-1]


def calls_named(env: Env, name: str) -> list[tuple[object, ...]]:
    return [call for call in env.calls if call[0] == name]


def without_ids(candidates: Sequence[Candidate]) -> tuple[Candidate, ...]:
    return tuple(dataclasses.replace(c, recommendation_id=NO_ID) for c in candidates)


def stored_embeddings(env: Env, entries: Sequence[tuple[str, float]]) -> list[EmbeddingCandidate]:
    """(구간, 유사도)마다 저장에 넘길 임베딩 후보. 곡 ID는 그 구간의 곡이다."""
    return [
        EmbeddingCandidate(
            track_id=SEGMENTS[segment][0],
            segment_id=env.fakes.segment_ids[segment],
            similarity=similarity,
        )
        for segment, similarity in entries
    ]


def search_call(env: Env, vector: tuple[float, ...], k: int = TOP_K) -> tuple[object, ...]:
    return ("search_segments", vector, env.fakes.model_ids[M4], k)


def vector_call(env: Env, scene: str, model: str = M4) -> tuple[object, ...]:
    return ("get_scene_vector", env.fakes.scene_ids[scene], env.fakes.model_ids[model])


def sign_calls(*keys: str) -> list[tuple[object, ...]]:
    return [("sign_get_url", key) for key in keys]


# --- designated_tracks(순수 함수) ----------------------------------------------------------------


def track(title: str, *refs: StreamingTrackRef, artist: str | None = None) -> MentionedTrack:
    return MentionedTrack(title=title, artist=artist, refs=tuple(refs))


def test_designated_tracks_keeps_the_tracks_with_refs_in_the_given_order() -> None:
    song_a = track("Song A", spotify(ID1), artist="Artist A")
    song_b = track("Song B")
    song_c = track("Song C", spotify(ID2), artist="Artist C")

    result = designated_tracks([song_a, song_b, song_c])

    assert result == (song_a, song_c)
    assert isinstance(result, tuple)
    # 돌려준 곡은 받은 객체 그대로다.
    assert result[0] is song_a
    assert result[1] is song_c


@pytest.mark.parametrize(
    "mentioned",
    [[], [track("Song B"), track("Song E")]],
    ids=["empty", "no-refs-only"],
)
def test_designated_tracks_is_empty_without_tracks_with_refs(
    mentioned: list[MentionedTrack],
) -> None:
    assert designated_tracks(mentioned) == ()


def test_designated_tracks_drops_later_tracks_sharing_a_ref_with_an_earlier_one() -> None:
    # TC-6.4.22의 넷. 같은 쌍의 곡은 앞의 것이 남는다.
    song_a = track("Song A", spotify(ID1))
    live = track("Song A live", spotify(ID1))
    song_c = track("Song C", spotify(ID2))
    again = track("Song A again", spotify(ID1))

    result = designated_tracks([song_a, live, song_c, again])

    assert result == (song_a, song_c)
    assert result[0] is song_a


def test_designated_tracks_compares_every_ref_of_a_track_whatever_the_service() -> None:
    # TC-6.4.27의 다섯. Song G는 쌍이 Song F와 같아서, Song I는 쌍이 Song H의 둘째 쌍과 같아서
    # 빠진다. Song J는 첫 쌍은 새것이지만 둘째 쌍이 Song H의 둘째 쌍과 같아서 빠진다. 들어오는 곡의
    # 첫 쌍만 견주는 구현은 Song J를 남겨 드러난다(2차 리뷰 TST-2).
    song_f = track("Song F", fake_ref("f123"))
    song_g = track("Song G", fake_ref("f123"))
    song_h = track("Song H", fake_ref("f456"), spotify(ID1))
    song_i = track("Song I", spotify(ID1))
    song_j = track("Song J", fake_ref("f999"), spotify(ID1))

    result = designated_tracks([song_f, song_g, song_h, song_i, song_j])

    assert result == (song_f, song_h)
    assert result[1].refs == (fake_ref("f456"), spotify(ID1))


def test_designated_tracks_treats_the_same_id_of_different_services_as_different_refs() -> None:
    # 곡 ID의 글자가 같아도 서비스가 다르면 다른 쌍이다. 쌍의 레코드도 이 함수도 곡 ID의 형식을
    # 검사하지 않는다.
    on_spotify = track("On one service", spotify(ID1))
    on_fake = track("On another service", fake_ref(ID1))

    assert designated_tracks([on_spotify, on_fake]) == (on_spotify, on_fake)


def test_designated_tracks_does_not_use_the_refs_of_a_dropped_track() -> None:
    # Q는 x가 P와 겹쳐 빠진다. R의 y는 후보로 둔 곡의 쌍이 아니므로 R은 남는다.
    x, y = spotify(ID1), spotify(ID2)
    p = track("P", x)
    q = track("Q", x, y)
    r = track("R", y)

    assert designated_tracks([p, q, r]) == (p, r)


def test_designated_tracks_does_not_change_what_it_receives() -> None:
    song_a = track("Song A", spotify(ID1))
    song_b = track("Song B")
    live = track("Song A live", spotify(ID1))
    mentioned = [song_a, song_b, live]
    snapshot = list(mentioned)

    designated_tracks(mentioned)
    as_tuple = designated_tracks(tuple(mentioned))

    assert mentioned == snapshot
    assert all(got is kept for got, kept in zip(mentioned, snapshot, strict=True))
    assert as_tuple == (song_a,)
    assert as_tuple[0] is song_a


# --- TC-6.4.19 s1의 임베딩 후보 ----------------------------------------------------------------


async def test_s1_candidates_are_the_three_segments_in_search_order_each_signed() -> None:
    env = make_env(signed=S1_SIGNED)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    ids = last_ids(env)
    # 순서, 곡과 구간, 곡의 정보, 주소와 만료 시각(가짜가 준 값 그대로), refs와 liked를 통째로 본다.
    assert result == Play(candidates=tuple(s1_embeddings(ids)))
    assert len({candidate.audio_url for candidate in candidates_of(result)}) == 3
    # 장면의 벡터는 s1의 것을 m4로 읽고, 검색에는 그 벡터와 m4와 k 10을 넘겼다. 서명은 검색이
    # 돌려준 구간마다 그 순서로 하고, 모두 끝난 뒤에 저장한다.
    assert env.calls == [
        ("find_scenes", BOOK_A, 1, 10, 20),
        ("find_embedding_model_id", M4),
        vector_call(env, "s1"),
        search_call(env, S1_VECTOR),
        *sign_calls("audio/track_a.mp3", "audio/track_a.mp3", "audio/track_b.mp3"),
        (
            "save_candidates",
            READER_ID,
            env.fakes.scene_ids["s1"],
            env.fakes.model_ids[M4],
            tuple(stored_embeddings(env, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])),
        ),
    ]


async def test_signed_urls_are_not_reused_across_requests() -> None:
    # 기본 가짜는 부를 때마다 다른 주소를 준다. 두 요청의 주소 여섯이 모두 달라야 한다.
    env = make_env()

    first = candidates_of(await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20)))
    second = candidates_of(await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20)))

    urls = [candidate.audio_url for candidate in (*first, *second)]
    assert all(url is not None for url in urls)
    assert len(set(urls)) == 6
    assert len(calls_named(env, "sign_get_url")) == 6


# --- TC-6.4.20 s2의 지정 곡 후보 -----------------------------------------------------------------


async def test_s2_candidates_put_the_designated_tracks_first_in_bundle_order() -> None:
    env = make_env(signed=S2_SIGNED)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    ids = last_ids(env)
    assert result == Play(candidates=s2_candidates(ids))
    # 서명은 임베딩 후보의 수만큼이다. 지정 곡 후보는 서명하지 않는다.
    assert env.calls[:4] == [
        ("find_scenes", BOOK_A, 1, 30, 40),
        ("find_embedding_model_id", M4),
        vector_call(env, "s2"),
        search_call(env, S2_VECTOR),
    ]
    assert env.calls[4:7] == sign_calls(
        "audio/track_b.mp3", "audio/track_a.mp3", "audio/track_a.mp3"
    )
    assert [call[0] for call in env.calls[7:]] == ["save_candidates"]


async def test_designated_candidate_without_an_artist_has_none() -> None:
    books = replace_scene(
        normal_state_books(),
        "t1",
        mentioned_tracks=(MentionedTrack(title="Song D", artist=None, refs=(spotify(ID1),)),),
    )
    env = make_env(books=books)

    result = await env.service.notify(BOOK_B, READER_ID, notice(1, 0, 10))

    (song_d,) = last_ids(env)
    assert result == Play(candidates=(designated(song_d, "Song D", None, (spotify(ID1),)),))


# --- TC-6.4.21 지정 곡은 k에 세지 않는다 -------------------------------------------------------


@pytest.mark.parametrize("top_k", [2, 1])
async def test_designated_candidates_are_not_counted_in_k(top_k: int) -> None:
    env = make_env(top_k=top_k, signed=S2_SIGNED[:top_k])

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    ids = last_ids(env)
    assert len(ids) == 2 + top_k
    assert result == Play(
        candidates=(*s2_designated(ids[:2]), *s2_embeddings(ids[2:], S2_SIGNED[:top_k]))
    )
    assert calls_named(env, "search_segments") == [search_call(env, S2_VECTOR, top_k)]


# --- TC-6.4.22 같은 쌍의 곡은 한 번만 -----------------------------------------------------------


async def test_tracks_sharing_a_ref_become_one_designated_candidate() -> None:
    books = replace_scene(
        normal_state_books(),
        "s2",
        mentioned_tracks=(
            track("Song A", spotify(ID1), artist="Artist A"),
            track("Song A live", spotify(ID1), artist="Artist A"),
            track("Song C", spotify(ID2), artist="Artist C"),
            track("Song A again", spotify(ID1), artist="Artist A"),
        ),
    )
    env = make_env(books=books, signed=S2_SIGNED)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    ids = last_ids(env)
    assert result == Play(candidates=s2_candidates(ids))
    [save] = calls_named(env, "save_candidates")
    stored = save[4]
    assert isinstance(stored, tuple)
    assert [c for c in stored if isinstance(c, DesignatedCandidate)] == [
        DesignatedCandidate(refs=(spotify(ID1),)),
        DesignatedCandidate(refs=(spotify(ID2),)),
    ]


# --- TC-6.4.23 장면에 그 모델의 벡터가 없으면 --------------------------------------------------


def test_book_b_scenes_have_no_m4_vector() -> None:
    # 전제: book_b의 장면에는 m4의 벡터가 없고, t1에만 쌍이 있는 언급된 곡이 있다.
    [book_b] = [book for book in normal_state_books() if book.id == BOOK_B]
    assert {scene.external_id: M4 in scene.embeddings for scene in book_b.scenes} == {
        "t1": False,
        "t2": False,
    }
    [t1, t2] = book_b.scenes
    assert [mentioned.refs for mentioned in t1.mentioned_tracks] == [(spotify(ID1),)]
    assert t2.mentioned_tracks == ()


async def test_scene_without_a_vector_has_only_designated_candidates_and_no_signing() -> None:
    env = make_env()

    result = await env.service.notify(BOOK_B, READER_ID, notice(1, 0, 10))

    (song_d,) = last_ids(env)
    assert result == Play(candidates=(designated(song_d, "Song D", "Artist D", (spotify(ID1),)),))
    # 장면의 벡터를 읽었지만 없었으므로 검색과 서명을 하지 않았다. 지정 곡 후보 하나를 저장했다.
    assert env.calls == [
        ("find_scenes", BOOK_B, 1, 0, 10),
        ("find_embedding_model_id", M4),
        vector_call(env, "t1"),
        (
            "save_candidates",
            READER_ID,
            env.fakes.scene_ids["t1"],
            env.fakes.model_ids[M4],
            (DesignatedCandidate(refs=(spotify(ID1),)),),
        ),
    ]


async def test_scene_without_a_vector_or_designated_tracks_plays_nothing_and_saves_nothing() -> (
    None
):
    env = make_env()

    result = await env.service.notify(BOOK_B, READER_ID, notice(1, 20, 30))

    assert result == Play(candidates=())
    assert isinstance(result, Play)
    assert env.calls == [
        ("find_scenes", BOOK_B, 1, 20, 30),
        ("find_embedding_model_id", M4),
        vector_call(env, "t2"),
    ]
    assert env.fakes.store.issued == []


# --- TC-6.4.24 등록되지 않은 임베딩 모델 --------------------------------------------------------


@pytest.mark.parametrize(
    ("book_id", "first", "last"),
    [(BOOK_A, 10, 20), (BOOK_B, 0, 10)],
    ids=["s1", "t1-with-designated"],
)
async def test_unregistered_model_raises_before_anything_else(
    book_id: str, first: int, last: int
) -> None:
    env = make_env(model=NONE_MODEL)

    with pytest.raises(EmbeddingModelNotRegisteredError) as raised:
        await env.service.notify(book_id, READER_ID, notice(1, first, last))

    # 공통 오류 형식이 아니므로, 공통 에러 처리가 500 INTERNAL_ERROR로 응답하고 스택을 남긴다.
    assert not isinstance(raised.value, AppError)
    # 문구에는 모델의 이름만 담는다.
    message = str(raised.value)
    assert NONE_MODEL in message
    for word in ("Song D", "Artist D", ID1, "audio/"):
        assert word not in message
    # 지정 곡 후보가 있는 장면이어도, 장면의 벡터를 읽지 않고 검색, 서명, 저장을 하지 않는다.
    assert env.calls == [
        ("find_scenes", book_id, 1, first, last),
        ("find_embedding_model_id", NONE_MODEL),
    ]
    assert env.fakes.store.issued == []


async def test_unregistered_model_does_not_matter_when_no_scene_overlaps() -> None:
    env = make_env(model=NONE_MODEL)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 50, 59))

    assert result == Keep()
    assert env.calls == [("find_scenes", BOOK_A, 1, 50, 59)]


async def test_model_id_is_looked_up_on_every_play() -> None:
    env = make_env()
    first = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))
    assert candidates_of(first)

    # 같은 service 객체로 부르는 사이에 m4를 없앤다. 담아 둔 ID를 쓰면 이번에도 play가 된다.
    del env.fakes.store.models[M4]
    before = len(env.calls)
    with pytest.raises(EmbeddingModelNotRegisteredError):
        await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    assert env.calls[before:] == [
        ("find_scenes", BOOK_A, 1, 10, 20),
        ("find_embedding_model_id", M4),
    ]
    assert len(env.fakes.store.issued) == 1


# --- TC-6.4.25 서명은 저장보다 먼저 ---------------------------------------------------------


async def test_signing_failure_propagates_and_nothing_is_saved(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    error = ObjectStorageError("저장소에 닿지 못했다")
    env = make_env(signed=S1_SIGNED, sign_error_at=(2, error))

    with pytest.raises(ObjectStorageError) as raised:
        await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    # 받은 예외 그대로 올라간다. 나머지 후보로 응답하거나 저장하지 않는다.
    assert raised.value is error
    assert env.calls == [
        ("find_scenes", BOOK_A, 1, 10, 20),
        ("find_embedding_model_id", M4),
        vector_call(env, "s1"),
        search_call(env, S1_VECTOR),
        *sign_calls("audio/track_a.mp3", "audio/track_a.mp3"),
    ]
    assert env.fakes.store.issued == []
    # 먼저 받은 주소가 예외의 문구에도 로그에도 없다.
    first_url = S1_SIGNED[0].url
    assert first_url not in str(raised.value)
    assert first_url not in caplog.text
    assert urlsplit(first_url).query not in caplog.text


async def test_every_signing_comes_before_the_single_save() -> None:
    env = make_env()

    await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    names = [call[0] for call in env.calls]
    signs = [index for index, name in enumerate(names) if name == "sign_get_url"]
    saves = [index for index, name in enumerate(names) if name == "save_candidates"]
    assert len(signs) == 3
    assert len(saves) == 1
    assert max(signs) < saves[0]


# --- TC-6.4.26 저장에 넘기는 것 -----------------------------------------------------------------


async def test_save_receives_all_candidates_once_in_response_order() -> None:
    env = make_env(signed=S2_SIGNED)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    [save] = calls_named(env, "save_candidates")
    assert save == (
        "save_candidates",
        READER_ID,
        env.fakes.scene_ids["s2"],
        env.fakes.model_ids[M4],
        (
            DesignatedCandidate(refs=(spotify(ID1),)),
            DesignatedCandidate(refs=(spotify(ID2),)),
            *stored_embeddings(env, [("b1", 1.0), ("a2", 0.8), ("a1", 0.0)]),
        ),
    )
    # 응답의 선곡 ID 다섯은 가짜가 돌려준 ID와 자리마다 같다.
    [issued] = env.fakes.store.issued
    assert [candidate.recommendation_id for candidate in candidates_of(result)] == list(issued)
    assert len(set(issued)) == 5


async def test_similarity_is_passed_as_the_search_returned_it() -> None:
    # a2의 벡터를 [1, 3, 0, 0]으로 바꾸면 가짜 검색이 내는 s2와의 유사도가 3/√10이다. 둥근 수가
    # 아니므로, 반올림하거나 1 − 값으로 다시 계산해 넘기면 드러난다.
    track_a, track_b = normal_state_tracks()
    a1, a2 = track_a.segments
    changed_a = dataclasses.replace(
        track_a,
        segments=(a1, dataclasses.replace(a2, embeddings={M4: [1.0, 3.0, 0.0, 0.0]})),
    )
    env = make_env(tracks=(changed_a, track_b))

    await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    [save] = calls_named(env, "save_candidates")
    stored = save[4]
    assert isinstance(stored, tuple)
    assert [c for c in stored if isinstance(c, EmbeddingCandidate)] == stored_embeddings(
        env, [("b1", 1.0), ("a2", 3 / math.sqrt(10)), ("a1", 0.0)]
    )


# --- TC-6.4.27 service는 쌍을 값으로만 다룬다 ---------------------------------------------------


FGHIJ = (
    track("Song F", fake_ref("f123"), artist="Artist F"),
    track("Song G", fake_ref("f123"), artist="Artist G"),
    track("Song H", fake_ref("f456"), spotify(ID1), artist="Artist H"),
    track("Song I", spotify(ID1), artist="Artist I"),
    # 첫 쌍은 새것이고 둘째 쌍이 Song H의 것과 같다(2차 리뷰 TST-2).
    track("Song J", fake_ref("f999"), spotify(ID1), artist="Artist J"),
)


@pytest.mark.parametrize("registered", [True, False], ids=["fake-registered", "not-registered"])
async def test_designated_candidates_carry_every_ref_whatever_the_registry(
    monkeypatch: pytest.MonkeyPatch, registered: bool
) -> None:
    if registered:
        add_fake_service(monkeypatch)
    env = make_env(
        books=replace_scene(normal_state_books(), "s1", mentioned_tracks=FGHIJ),
        signed=S1_SIGNED,
    )

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    ids = last_ids(env)
    song_f_refs = (fake_ref("f123"),)
    song_h_refs = (fake_ref("f456"), spotify(ID1))
    assert result == Play(
        candidates=(
            designated(ids[0], "Song F", "Artist F", song_f_refs),
            designated(ids[1], "Song H", "Artist H", song_h_refs),
            *s1_embeddings(ids[2:]),
        )
    )
    [save] = calls_named(env, "save_candidates")
    assert save[4] == (
        DesignatedCandidate(refs=song_f_refs),
        DesignatedCandidate(refs=song_h_refs),
        *stored_embeddings(env, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)]),
    )


def test_service_and_scene_choice_do_not_know_the_service_name() -> None:
    for path in (SERVICE_PATH, SCENE_CHOICE_PATH):
        assert "spotify" not in path.read_text(encoding="utf-8").lower(), path


def _app_modules_outside(modules: set[str], allowed: tuple[str, ...]) -> set[str]:
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}
    return {
        name
        for name in app_modules
        if not any(name == prefix or name.startswith(f"{prefix}.") for prefix in allowed)
    }


def test_scene_choice_imports_only_the_standard_library_and_app_core() -> None:
    modules = imported_modules(SCENE_CHOICE_PATH)
    assert "app.core.ports" in modules
    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set(), top_level
    assert _app_modules_outside(modules, ("app.core",)) == set()


def test_service_imports_only_the_standard_library_app_core_and_scene_choice() -> None:
    modules = imported_modules(SERVICE_PATH)
    assert "app.core.ports" in modules
    assert "app.recommendation.scene_choice" in modules
    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set(), top_level
    allowed = ("app.core", "app.recommendation.scene_choice")
    assert _app_modules_outside(modules, allowed) == set()


FORBIDDEN_IN_SERVICE = (
    "sqlalchemy",
    "fastapi",
    "app.books",
    "app.music",
    "app.adapters",
    "app.spotify",
    "app.recommendation.repository",
    "app.recommendation.models",
    "app.core.streaming",
)


def test_service_does_not_import_the_registry_storage_or_other_feature_folders() -> None:
    modules = imported_modules(SERVICE_PATH)
    assert "app.core.ports" in modules  # 전제: 도우미가 import를 찾는다
    found = {
        name
        for name in modules
        for forbidden in FORBIDDEN_IN_SERVICE
        if name == forbidden or name.startswith(f"{forbidden}.")
    }
    assert found == set()


# --- TC-6.4.17의 남은 단언 ------------------------------------------------------------------------


async def test_same_request_without_a_current_candidate_saves_twice_with_new_ids() -> None:
    env = make_env()

    first = candidates_of(await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20)))
    second = candidates_of(await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20)))

    assert len(calls_named(env, "save_candidates")) == 2
    first_ids = {candidate.recommendation_id for candidate in first}
    second_ids = {candidate.recommendation_id for candidate in second}
    assert len(first_ids) == len(second_ids) == 3
    assert first_ids.isdisjoint(second_ids)
    assert [set(ids) for ids in env.fakes.store.issued] == [first_ids, second_ids]


# --- TC-6.4.18의 남은 단언 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("user", "scene"),
    [("reader", "s2"), (None, None), ("other", "s1"), ("reader", "old")],
    ids=["reader-s2", "unknown", "other-s1", "reader-old"],
)
async def test_current_candidate_of_another_scene_or_unknown_gets_the_s1_candidates(
    user: str | None, scene: str | None
) -> None:
    env = make_env(signed=S1_SIGNED)
    if user is None or scene is None:
        current = UNKNOWN_RECOMMENDATION_ID
    else:
        user_id = {"reader": READER_ID, "other": OTHER_ID}[user]
        current = env.fakes.store.add_record(user_id=user_id, scene_id=env.fakes.scene_ids[scene])

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20, current))

    # 네 경우의 후보는 선곡 ID를 빼면 모두 TC-6.4.19의 셋과 같다.
    assert without_ids(candidates_of(result)) == without_ids(s1_embeddings([NO_ID] * 3))
    assert result == Play(candidates=tuple(s1_embeddings(last_ids(env))))


async def test_current_candidate_of_s1_on_20_32_gets_the_s2_candidates() -> None:
    env = make_env(signed=S2_SIGNED)
    current = env.fakes.store.add_record(user_id=READER_ID, scene_id=env.fakes.scene_ids["s1"])

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 20, 32, current))

    assert result == Play(candidates=s2_candidates(last_ids(env)))


# --- 로그 (TC-6.4.35 가운데 service가 맡는 부분) --------------------------------------------

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def numbers_in(message: str) -> list[int]:
    """메시지에 홀로 적힌 정수. UUID와 m4처럼 글자에 붙은 숫자는 세지 않는다."""
    return [int(number) for number in re.findall(r"(?<![\w-])\d+", _UUID.sub(" ", message))]


async def test_play_and_keep_leave_one_line_each_without_titles_urls_or_track_ids(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    env = make_env()

    played = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))
    candidates = candidates_of(played)
    no_scene = await env.service.notify(BOOK_A, READER_ID, notice(1, 50, 59))
    same_scene = await env.service.notify(
        BOOK_A, READER_ID, notice(1, 30, 40, candidates[0].recommendation_id)
    )
    assert (no_scene, same_scene) == (Keep(), Keep())

    messages = [record.getMessage() for record in caplog.records if record.name == SERVICE_LOGGER]
    assert len(messages) == 3, messages
    play_log, no_scene_log, same_scene_log = messages
    s2_id = str(env.fakes.scene_ids["s2"])
    scene_ids = [str(scene_id) for scene_id in env.fakes.scene_ids.values()]

    # play: 책, 사용자, 고른 장면, 응답의 종류, 뽑힌 이유별 후보의 수(지정 곡 2, 임베딩 3), 모델
    assert BOOK_A in play_log
    assert str(READER_ID) in play_log
    assert s2_id in play_log
    assert "play" in play_log
    assert "keep" not in play_log
    assert {2, 3} <= set(numbers_in(play_log)), play_log
    assert M4 in play_log

    # 겹치는 장면이 없는 keep: 책, 사용자, 응답의 종류. 장면의 ID도 모델의 이름도 없다.
    assert BOOK_A in no_scene_log
    assert str(READER_ID) in no_scene_log
    assert "keep" in no_scene_log
    assert "play" not in no_scene_log
    assert not [scene_id for scene_id in scene_ids if scene_id in no_scene_log]
    assert M4 not in no_scene_log

    # 같은 장면의 keep: 고른 장면의 ID가 있고 모델의 이름은 없다.
    assert BOOK_A in same_scene_log
    assert str(READER_ID) in same_scene_log
    assert "keep" in same_scene_log
    assert s2_id in same_scene_log
    assert M4 not in same_scene_log

    forbidden = [
        "Song A",
        "Song C",
        "Quiet Streets",
        "Moonlight Sonata",
        "audio/track_a.mp3",
        "audio/track_b.mp3",
        ID1,
        ID2,
    ]
    for candidate in candidates:
        if candidate.audio_url is not None:
            forbidden += [candidate.audio_url, urlsplit(candidate.audio_url).query]
    assert len(forbidden) == 8 + 2 * 3
    for text in (caplog.text, *messages):
        for word in forbidden:
            assert word not in text, word
