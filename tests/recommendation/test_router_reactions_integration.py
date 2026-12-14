"""위치 알림이 후보에 담는 좋아요와 싫어요의 표시를 실제 저장소, 데이터베이스와 이은 통합 테스트.

docs/backlog/epic-7/testcase.md의 TC-7.4.6(흐름), TC-7.4.7(곡을 다시 적재한 뒤), TC-7.4.8(싫어요한
후보도 그대로 나온다), TC-7.4.9(문장의 수)를 확인한다. 계약은 docs/API.md 4.7절의 track 표와
4.8절이고, 상태의 규칙은 ADR-077, 상태를 읽는 곳과 문장의 수는 ADR-078, 좋아요와 싫어요를 후보를
고르는 데 쓰지 않는 것은 D-75가 정한다. 방식은 tests/recommendation/test_router_integration.py와
같다.

- 앱은 create_app()으로 만들고, 저장소와 트랜잭션(DbSession)은 실제의 것을 쓴다. 음원 저장소는
  tests/support/music.py의 FakeObjectStorage를 set_object_storage_factory로 끼운다. 어느 케이스도
  네트워크에 요청하지 않는다.
- 상태는 tests/support/recommendation.py의 store_normal_books, store_normal_tracks,
  store_normal_logins로 넣는다(testcase.md의 "정상 상태"). 선곡 기록은 위치 알림이 만든다. 설정의
  DEFAULT_EMBEDDING_MODEL은 m4, RECOMMENDATION_TOP_K는 10이다.
- 반응은 실제 경로 POST /api/recommendations/{id}/events로 보낸다. 위치 알림과 반응 모두 상태를
  바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다.
- 후보는 지정 곡이면 (제목, spotify_track_id)로, 임베딩 후보면 (곡 ID, 구간의 시작 위치)로
  가리킨다.
- 문장의 수는 관문이 보내는 문장을 빼고 센다. 경로가 쓰는 것과 같은 방법(get_position_service)으로
  조립한 service를 테스트의 이벤트 루프에서 부르며 센다(TC-6.4.33과 같은 방법, Counter).
"""

import dataclasses
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import SegmentToStore
from app.core.storage import set_object_storage_factory
from app.main import create_app
from app.recommendation.service import Keep, Play
from tests.books.test_router_integration import SESSION_COOKIE
from tests.playback.test_repository import (
    FILLER_ROW_COUNT,
    StateRow,
    filler_track_ids,
    insert_states,
)
from tests.playback.test_repository import dislike_rows as dislike_rows_of
from tests.playback.test_repository import like_rows as like_rows_of
from tests.recommendation.test_router_integration import (
    Counted,
    Counter,
    candidate_ids,
    new_rows,
    position_body,
    position_url,
    recommendation_rows,
    storage_factory,
    use_settings,
)
from tests.recommendation.test_router_integration import post as post_position
from tests.support.music import FakeObjectStorage
from tests.support.recommendation import (
    BOOK_A,
    BOOK_B,
    M4,
    READER_ID,
    StoredTracks,
    add_normal_users,
    normal_state_tracks,
    save_normal_books,
    save_normal_tracks,
    store_normal_books,
    store_normal_logins,
    store_normal_tracks,
)
from tests.support.settings import TEST_FRONTEND_URL
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.integration

# 후보를 가리키는 값. 지정 곡은 (제목, spotify_track_id), 임베딩 후보는 (곡 ID, 구간의 시작 위치)다.
type Key = tuple[str, object]
SONG_A: Key = ("Song A", ID1)
SONG_C: Key = ("Song C", ID2)
SONG_D: Key = ("Song D", ID1)
B1: Key = ("track_b", 10000)
A2: Key = ("track_a", 40000)
A1: Key = ("track_a", 0)
# s2의 범위 (30, 40)의 다섯 후보. TC-6.4.20의 순서다.
S2_ORDER = [SONG_A, SONG_C, B1, A2, A1]

# likes나 dislikes라는 테이블 이름이 든 문장. dislikes 안의 likes는 낱말의 경계가 아니므로 한 번만
# 잡힌다.
STATE_TABLES = re.compile(r"\b(?:dis)?likes\b", re.IGNORECASE)
# 벡터 검색의 문장. 구간을 읽는 문장은 이것뿐이다.
TRACK_SEGMENTS = re.compile(r"\btrack_segments\b", re.IGNORECASE)


# --- 준비 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Normal:
    """데이터베이스에 넣은 "정상 상태"의 곡과 두 사용자의 쿠키 값."""

    url: str
    tracks: StoredTracks
    tokens: Mapping[str, str]  # "reader", "other" → 쿠키 값


@pytest.fixture
def normal(clean_db: str, monkeypatch: pytest.MonkeyPatch) -> Normal:
    """testcase.md의 "정상 상태"와 reader, other의 로그인 상태. 설정은 m4와 k 10이다."""
    store_normal_books(clean_db)
    tracks = store_normal_tracks(clean_db)
    tokens = store_normal_logins(clean_db)
    use_settings(monkeypatch)
    return Normal(url=clean_db, tracks=tracks, tokens=tokens)


@pytest.fixture
def client(normal: Normal) -> Iterator[TestClient]:
    app = create_app()
    set_object_storage_factory(app, storage_factory(FakeObjectStorage()))
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def notify(
    client: TestClient,
    token: str,
    first: int,
    last: int,
    current: UUID | None = None,
    *,
    book_id: str = BOOK_A,
) -> httpx.Response:
    """1장의 (first, last)로 위치 알림을 보낸다. 응답은 200이어야 한다."""
    response = post_position(
        client, token, position_body(first, last, current), url=position_url(book_id)
    )
    assert response.status_code == 200, response.text
    return response


def react(client: TestClient, token: str, recommendation_id: UUID, reaction_type: str) -> None:
    """실제 경로로 반응 하나를 보낸다. 응답은 본문이 없는 204여야 한다."""
    client.cookies.clear()
    response = client.post(
        f"/api/recommendations/{recommendation_id}/events",
        content=f'{{"type": "{reaction_type}", "position_ms": 1000}}'.encode(),
        headers={
            "Content-Type": "application/json",
            "Cookie": f"{SESSION_COOKIE}={token}",
            "Origin": TEST_FRONTEND_URL,
        },
    )
    assert response.status_code == 204, response.text
    assert response.content == b""


def candidates_of(response: httpx.Response) -> list[dict[str, Any]]:
    body = response.json()
    assert body["action"] == "play", body
    return body["candidates"]


def key(candidate: Mapping[str, Any]) -> Key:
    track = candidate["track"]
    if candidate["selection_reason"] == "designated":
        return (track["title"], track["spotify_track_id"])
    return (track["id"], track["segment"]["start_ms"])


def marks(response: httpx.Response) -> list[tuple[Key, bool, bool]]:
    """후보마다 (가리키는 값, liked, disliked). 응답의 순서다."""
    return [(key(c), c["track"]["liked"], c["track"]["disliked"]) for c in candidates_of(response)]


def ids_by_key(response: httpx.Response) -> dict[Key, UUID]:
    found = {key(c): UUID(c["recommendation_id"]) for c in candidates_of(response)}
    assert len(found) == len(candidates_of(response)), "가리키는 값이 겹친다"
    return found


def picked(response: httpx.Response) -> list[dict[str, Any]]:
    """후보에서 선곡 ID, 서명된 주소와 그 만료 시각, 두 표시를 뺀 것. 응답의 순서다.

    서명된 주소는 서명할 때마다 다르므로 견주지 않는다.
    """
    ignored = {"audio_url", "audio_url_expires_at", "liked", "disliked"}
    return [
        {
            "selection_reason": c["selection_reason"],
            "track": {name: value for name, value in c["track"].items() if name not in ignored},
        }
        for c in candidates_of(response)
    ]


# --- TC-7.4.6 흐름 ---------------------------------------------------------------


def test_marks_are_the_users_states_at_the_moment_of_the_response(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.4.6. 표시는 응답을 만든 순간의 그 사용자의 상태이며, 장면과 책을 가리지 않는다.

    다른 사용자의 상태는 보이지 않고, 취소하면 표시가 없어진다.
    """
    reader, other = normal.tokens["reader"], normal.tokens["other"]

    # (1) 상태가 없다.
    first = notify(client, reader, 30, 40)
    assert marks(first) == [(k, False, False) for k in S2_ORDER]

    # (2) a1과 Song A에 좋아요, a2와 Song C에 싫어요.
    ids = ids_by_key(first)
    react(client, reader, ids[A1], "liked")
    react(client, reader, ids[A2], "disliked")
    react(client, reader, ids[SONG_A], "liked")
    react(client, reader, ids[SONG_C], "disliked")

    # (3) 순서, 곡, 구간은 (1)과 같다. a1의 좋아요는 곡에 달려 a2에도 보인다.
    third = notify(client, reader, 30, 40)
    assert picked(third) == picked(first)
    assert marks(third) == [
        (SONG_A, True, False),
        (SONG_C, False, True),
        (B1, False, False),
        (A2, True, True),
        (A1, True, False),
    ]

    # (4) 다른 책의 다른 장면에 나온 같은 Spotify 곡(ID1)에도 좋아요가 보인다.
    fourth = notify(client, reader, 0, 10, book_id=BOOK_B)
    assert marks(fourth) == [(SONG_D, True, False)]

    # (5) other에게는 reader의 상태가 보이지 않는다.
    fifth = notify(client, other, 30, 40)
    assert marks(fifth) == [(k, False, False) for k in S2_ORDER]

    # (6) (3)의 후보로 Song A의 좋아요와 Song C의 싫어요를 취소한다.
    third_ids = ids_by_key(third)
    react(client, reader, third_ids[SONG_A], "unliked")
    react(client, reader, third_ids[SONG_C], "undisliked")
    sixth = notify(client, reader, 30, 40)
    assert picked(sixth) == picked(first)
    assert marks(sixth) == [
        (SONG_A, False, False),
        (SONG_C, False, False),
        (B1, False, False),
        (A2, True, True),
        (A1, True, False),
    ]


# --- TC-7.4.7 곡을 다시 적재한 뒤 ----------------------------------------------------


def test_like_stays_with_the_track_and_dislike_with_the_old_segment(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.4.7. track_a를 구간 a3 하나로 다시 적재해도 좋아요는 곡에 남고, 옛 구간 a1의 싫어요는
    새 구간 a3에 옮겨 가지 않는다.
    """
    reader = normal.tokens["reader"]
    first = notify(client, reader, 30, 40)
    a1_id = ids_by_key(first)[A1]
    react(client, reader, a1_id, "liked")
    react(client, reader, a1_id, "disliked")

    track_a, _ = normal_state_tracks()
    # 전제: 정상 상태의 track_a이고, 그 구간의 벡터는 모델 하나의 것이다.
    assert track_a.id == "track_a"
    [model] = {name for segment in track_a.segments for name in segment.embeddings}
    a3 = SegmentToStore(
        external_id="a3",
        start_ms=0,
        end_ms=40000,
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        embeddings={model: [1.0, 0.0, 0.0, 0.0]},
    )
    stored = store_normal_tracks(normal.url, [dataclasses.replace(track_a, segments=(a3,))])
    # 전제: 새 버전의 구간이며 옛 구간 a1과 ID가 다르다.
    assert set(stored.segment_ids) == {"a3"}
    assert stored.segment_ids["a3"] != normal.tracks.segment_ids["a1"]

    s1 = notify(client, reader, 10, 20)

    assert marks(s1) == [(("track_a", 0), True, False), (B1, False, False)]
    a3_candidate, b1_candidate = candidate_ids(s1)
    rows = {row["id"]: row for row in recommendation_rows(normal.url)}
    assert rows[a3_candidate]["segment_id"] == stored.segment_ids["a3"]
    assert rows[b1_candidate]["segment_id"] == normal.tracks.segment_ids["b1"]


# --- TC-7.4.8 싫어요한 후보도 그대로 나온다 -----------------------------------------------


def test_disliked_candidates_come_back_in_place_and_keep_still_works(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.4.8. 다섯 후보를 모두 싫어요해도 다시 받으면 같은 다섯이 같은 순서로 나온다.

    새 후보 목록의 다섯 행이 recommendations에 더해지고, 그 후보의 선곡 ID를 붙이면 keep이다.
    """
    reader = normal.tokens["reader"]
    first = notify(client, reader, 30, 40)
    for recommendation_id in candidate_ids(first):
        react(client, reader, recommendation_id, "disliked")

    before = recommendation_rows(normal.url)
    again = notify(client, reader, 30, 40)
    after = recommendation_rows(normal.url)

    assert picked(again) == picked(first)
    assert marks(again) == [(k, False, True) for k in S2_ORDER]
    added = new_rows(before, after)
    assert len(added) == 5
    assert [row["id"] for row in added] == candidate_ids(again)
    for recommendation_id in candidate_ids(again):
        kept = notify(client, reader, 30, 40, recommendation_id)
        assert kept.json() == {"action": "keep"}
    assert recommendation_rows(normal.url) == after


# --- TC-7.4.9 문장의 수 ------------------------------------------------------------


@dataclass(frozen=True)
class Round:
    """한 상태에서 종류마다 service.notify 한 번이 보낸 문장."""

    empty: Counted  # 장면이 없는 범위 (50, 59)
    s2_play: Counted  # s2의 play, null
    keep: Counted  # s2의 후보를 재생 중일 때 같은 장면 (41, 49)
    play_null: Counted  # s1의 play, null
    play_with_id: Counted  # s1의 play, s2의 후보의 선곡 ID
    t2_play: Counted  # 후보가 없는 t2의 play

    def kinds(self) -> dict[str, Counted]:
        return {field.name: getattr(self, field.name) for field in dataclasses.fields(self)}


async def count_round(counter: Counter) -> Round:
    empty = await counter.count(BOOK_A, 50, 59)
    s2_play = await counter.count(BOOK_A, 30, 40)
    keep = await counter.count(BOOK_A, 41, 49, s2_play.first_id())
    play_null = await counter.count(BOOK_A, 10, 20)
    play_with_id = await counter.count(BOOK_A, 10, 20, s2_play.first_id())
    t2_play = await counter.count(BOOK_B, 20, 30)
    return Round(empty, s2_play, keep, play_null, play_with_id, t2_play)


def state_reads(statements: Sequence[str]) -> list[str]:
    return [statement for statement in statements if STATE_TABLES.search(statement)]


def test_state_tables_pattern() -> None:
    # 아래 검사가 꼴을 놓치면 두 테이블을 읽는 문장이 있어도 초록이 된다.
    assert STATE_TABLES.search("SELECT 'liked' FROM likes WHERE likes.user_id = $1")
    assert STATE_TABLES.search("SELECT 'disliked' FROM dislikes WHERE user_id = $1")
    assert len(STATE_TABLES.findall("SELECT 1 FROM dislikes")) == 1
    assert not STATE_TABLES.search("SELECT liked_at FROM recommendations")


async def test_statement_count_does_not_grow_with_the_states_or_k(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-7.4.9. 장면이 없는 범위는 한 문장, 같은 장면의 keep은 두 문장 이하, play는 일곱 문장
    이하다.

    reader의 likes와 dislikes에 쌍의 행이 500개씩 있어도, k가 1이어도 종류마다 수가 같다. 두
    테이블을 읽는 문장은 후보가 있는 play마다 정확히 하나이고, keep과 후보가 없는 play와 벡터 검색의
    문장은 두 테이블을 읽지 않는다.
    """
    await save_normal_books(db_session_factory)
    await save_normal_tracks(db_session_factory)
    await add_normal_users(db_session_factory)

    rounds: dict[str, Round] = {}
    async with db_session_factory() as session:
        counter = Counter(db_engine, session)
        use_settings(monkeypatch, model=M4, top_k=10)
        rounds["empty-k10"] = await count_round(counter)

        # 채움 행은 다른 연결에서 넣고 커밋하므로, 이 세션의 다음 문장부터 보인다(READ COMMITTED).
        filler: list[StateRow] = [
            (READER_ID, None, "spotify", value) for value in filler_track_ids(FILLER_ROW_COUNT)
        ]
        await insert_states(db_engine, likes=filler, dislikes=filler)
        for top_k in (1, 10):
            use_settings(monkeypatch, model=M4, top_k=top_k)
            rounds[f"filled-k{top_k}"] = await count_round(counter)
        await session.rollback()

    # 전제: 채움 행이 있고, 결과가 케이스가 뜻한 종류이며, k가 후보의 수를 바꿨다.
    assert len(await like_rows_of(db_engine)) == FILLER_ROW_COUNT
    assert len(await dislike_rows_of(db_engine)) == FILLER_ROW_COUNT
    for counted_round in rounds.values():
        assert isinstance(counted_round.empty.result, Keep)
        assert isinstance(counted_round.keep.result, Keep)
        assert counted_round.t2_play.result == Play(candidates=())
        for play in (counted_round.s2_play, counted_round.play_null, counted_round.play_with_id):
            assert isinstance(play.result, Play) and play.result.candidates
    for name, top_k in (("empty-k10", 10), ("filled-k1", 1), ("filled-k10", 10)):
        result = rounds[name].play_null.result
        assert isinstance(result, Play)
        assert len(result.candidates) == min(top_k, 3), name

    for name, counted_round in rounds.items():
        kinds = counted_round.kinds()
        assert len(kinds["empty"].statements) == 1, (name, kinds["empty"].statements)
        assert len(kinds["keep"].statements) <= 2, (name, kinds["keep"].statements)
        for kind in ("s2_play", "play_null", "play_with_id"):
            statements = kinds[kind].statements
            assert len(statements) <= 7, (name, kind, statements)
            assert len(state_reads(statements)) == 1, (name, kind, statements)
            searches = [s for s in statements if TRACK_SEGMENTS.search(s)]
            assert len(searches) == 1, (name, kind, statements)
            assert state_reads(searches) == [], (name, kind, searches)
        for kind in ("empty", "keep", "t2_play"):
            assert state_reads(kinds[kind].statements) == [], (name, kind)

    # 상태 테이블의 행 수와 k가 달라져도 종류마다 같은 수다.
    expected = {kind: len(c.statements) for kind, c in rounds["empty-k10"].kinds().items()}
    for name, counted_round in rounds.items():
        found = {kind: len(c.statements) for kind, c in counted_round.kinds().items()}
        assert found == expected, name
