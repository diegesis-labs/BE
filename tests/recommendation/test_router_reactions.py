"""위치 알림의 경로가 후보의 좋아요와 싫어요의 표시를 응답에 담는 방법(E7 S7.4)의 단위 테스트.

docs/backlog/epic-7/testcase.md의 TC-7.4.5(응답의 본문과 문서)와, 경로가 상태 읽기의 구현체를
app/playback/repository.py의 의존성 함수로 넣는 방법(ADR-078)을 확인한다. 계약은 docs/API.md
4.7절의 track 표다. 방식은 tests/recommendation/test_router.py와 같다.

- "가짜 service"(RecordingService)는 app.dependency_overrides[get_position_service]로 끼운다.
- "실제 service와 가짜 포트"는 세 저장소의 의존성 함수, get_object_storage,
  get_playback_repository를 가짜로 덮어쓰고, get_position_service는 덮어쓰지 않는다.
- 기대하는 응답의 JSON은 글자 그대로 적는다.
- 상태를 바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다(test_router.py의 post).
"""

import dataclasses
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, get_type_hints
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.params import Depends
from fastapi.testclient import TestClient

from app.books.repository import get_books_repository
from app.core import security
from app.core.config import get_settings
from app.core.gate import get_login_lookup
from app.core.ports import ReactionStates, StreamingTrackRef
from app.core.storage import get_object_storage
from app.main import create_app
from app.music.repository import get_music_repository
from app.playback.repository import get_playback_repository
from app.recommendation.repository import get_recommendation_repository
from app.recommendation.router import get_position_service
from app.recommendation.service import Play
from tests.books.test_router import OPENAPI_PATH, USER_EMAIL, USER_TOKEN
from tests.recommendation.test_router import (
    VALID_BODY,
    RecordingService,
    designated_candidate,
    embedding_candidate,
    post,
)
from tests.support.auth_fakes import FakeAuthStore
from tests.support.music import FakeObjectStorage
from tests.support.playback import FakeReactionStateReader
from tests.support.recommendation import M4, normal_fakes
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.usefixtures("app_env")

# track의 열두 필드. 계약(API.md 4.7절)의 순서다.
TRACK_FIELDS = [
    "id",
    "title",
    "artist",
    "spotify_track_id",
    "audio_url",
    "audio_url_expires_at",
    "duration_ms",
    "segment",
    "license",
    "attribution",
    "liked",
    "disliked",
]


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def auth_store() -> tuple[FakeAuthStore, UUID]:
    """역할이 user인 사람 하나가 로그인한 상태와 그 사람의 ID."""
    store = FakeAuthStore()
    # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
    store.allow(USER_EMAIL, "user")
    user = store.put_user(USER_EMAIL, google_sub=f"sub-{USER_EMAIL}")
    store.put_login_session(
        security.hash_token(USER_TOKEN), user.id, datetime.now(UTC) + timedelta(days=1)
    )
    return store, user.id


@pytest.fixture
def fake_client(
    auth_store: tuple[FakeAuthStore, UUID], service: RecordingService
) -> Iterator[TestClient]:
    """가짜 service를 끼운 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: auth_store[0]
    app.dependency_overrides[get_position_service] = lambda: service
    with TestClient(app) as client:
        yield client


@pytest.fixture
def service() -> RecordingService:
    return RecordingService()


@pytest.fixture
def document(fake_client: TestClient) -> dict[str, Any]:
    return fake_client.get(OPENAPI_PATH).json()


# --- TC-7.4.5 응답의 본문과 문서 ----------------------------------------------------


def test_track_carries_both_marks_as_the_service_gave(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-7.4.5. 두 후보의 track은 정확히 열두 필드이고, 두 표시가 service가 준 값 그대로다.

    지정 곡 후보는 (true, false), 임베딩 후보는 (false, true)다. liked를 disliked에 담거나 그
    반대로 담으면 두 후보가 모두 틀린다.
    """
    service.result = Play(
        candidates=(
            dataclasses.replace(designated_candidate(), liked=True, disliked=False),
            dataclasses.replace(embedding_candidate(), liked=False, disliked=True),
        )
    )

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    found = response.json()
    for candidate in found["candidates"]:
        assert list(candidate["track"]) == TRACK_FIELDS
    assert found == {
        "action": "play",
        "candidates": [
            {
                "recommendation_id": "2f6c1d7e-9a4b-4c3d-8e5f-6a7b8c9d0e1f",
                "selection_reason": "designated",
                "track": {
                    "id": None,
                    "title": "Song A",
                    "artist": "Artist A",
                    "spotify_track_id": "0aB1cD2eF3gH4iJ5kL6mN7",
                    "audio_url": None,
                    "audio_url_expires_at": None,
                    "duration_ms": None,
                    "segment": None,
                    "license": None,
                    "attribution": None,
                    "liked": True,
                    "disliked": False,
                },
            },
            {
                "recommendation_id": "c41e7a90-6b2d-4f0a-b1c3-9e8d7f6a5b40",
                "selection_reason": "embedding",
                "track": {
                    "id": "track_a",
                    "title": "Quiet Streets",
                    "artist": "Example Artist",
                    "spotify_track_id": None,
                    "audio_url": (
                        "https://signed.example/audio/track_a.mp3"
                        "?X-Amz-Expires=3600&X-Amz-Signature=3f9a1c&sig=7"
                    ),
                    "audio_url_expires_at": "2026-12-06T13:00:00Z",
                    "duration_ms": 180000,
                    "segment": {"start_ms": 0, "end_ms": 40000},
                    "license": "CC-BY-4.0",
                    "attribution": "Quiet Streets by Example Artist, CC BY 4.0",
                    "liked": False,
                    "disliked": True,
                },
            },
        ],
    }


def test_disliked_is_documented_as_a_required_boolean_that_is_never_null(
    document: dict[str, Any],
) -> None:
    """TC-7.4.5. 문서의 PositionTrack에서 disliked는 필수이고 null을 받지 않는 불리언이다.

    liked와 같은 모양이다. 선택 필드나 bool | None으로 실으면 프론트엔드가 문서에서 만든 타입에서
    undefined나 null이 될 수 있다.
    """
    track = document["components"]["schemas"]["PositionTrack"]

    assert list(track["properties"]) == TRACK_FIELDS
    assert set(track["required"]) == set(TRACK_FIELDS)
    for name in ("liked", "disliked"):
        field_schema = track["properties"][name]
        assert field_schema == {"type": "boolean", "title": name.capitalize()}, name
        assert "anyOf" not in field_schema
        assert "default" not in field_schema


# --- 조립 (실제 service와 가짜 포트) ------------------------------------------------


def test_reactions_come_from_the_playback_repository_dependency() -> None:
    """get_position_service는 상태 읽기의 구현체를 get_playback_repository로 받는다(ADR-078)."""
    hints = get_type_hints(get_position_service, include_extras=True)

    [dependency] = [
        metadata for metadata in hints["reactions"].__metadata__ if isinstance(metadata, Depends)
    ]
    assert dependency.dependency is get_playback_repository


def test_play_marks_come_from_the_state_reader_put_in_by_the_dependency(
    auth_store: tuple[FakeAuthStore, UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """get_playback_repository를 덮어쓴 가짜가 한 번 불리고, 응답의 표시가 그 가짜의 상태를 따른다.

    get_position_service는 덮어쓰지 않는다. 가짜가 받은 사용자는 쿠키의 사용자다.
    """
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", M4)
    get_settings.cache_clear()
    store, user_id = auth_store
    fakes = normal_fakes()
    reaction_calls: list[tuple[object, ...]] = []
    reactions = FakeReactionStateReader(
        ReactionStates(
            liked_track_ids=frozenset({"track_a"}),
            liked_refs=frozenset({spotify(ID2)}),
            disliked_segment_ids=frozenset({fakes.segment_ids["a2"]}),
            disliked_refs=frozenset({spotify(ID1)}),
        ),
        calls=reaction_calls,
    )
    app: FastAPI = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: store
    app.dependency_overrides[get_books_repository] = lambda: fakes.scenes
    app.dependency_overrides[get_music_repository] = lambda: fakes.search
    app.dependency_overrides[get_recommendation_repository] = lambda: fakes.store
    app.dependency_overrides[get_object_storage] = lambda: FakeObjectStorage()
    app.dependency_overrides[get_playback_repository] = lambda: reactions

    with TestClient(app) as client:
        response = post(client, VALID_BODY)

    assert response.status_code == 200, response.text
    assert [
        (
            c["track"]["title"],
            c["track"]["spotify_track_id"],
            c["track"]["id"],
            c["track"]["segment"],
            c["track"]["liked"],
            c["track"]["disliked"],
        )
        for c in response.json()["candidates"]
    ] == [
        ("Song A", ID1, None, None, False, True),
        ("Song C", ID2, None, None, True, False),
        ("Moonlight Sonata", None, "track_b", {"start_ms": 10000, "end_ms": 70000}, False, False),
        ("Quiet Streets", None, "track_a", {"start_ms": 40000, "end_ms": 95000}, True, True),
        ("Quiet Streets", None, "track_a", {"start_ms": 0, "end_ms": 40000}, True, False),
    ]
    [call] = reaction_calls
    assert call[0] == "find_reaction_states"
    assert call[1] == user_id
