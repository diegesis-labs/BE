"""위치 알림의 경로(POST /api/books/{book_id}/position, app/recommendation/router.py)의 단위 테스트.

docs/backlog/epic-6/testcase.md의 TC-6.4.28(형식), TC-6.4.29(응답의 본문), TC-6.4.30(관문과 출처
확인), TC-6.4.31(문서), TC-6.4.13의 응답 쪽(등록표와 응답 형식)과, 경로가 service를 조립하는 방법을
확인한다. 계약은 docs/API.md 2.2절 ~ 2.4절과 4.7절이고, 본문을 관문 뒤에 읽는 방식은 ADR-076, 검증의
순서는 ADR-072, 구현체를 넣는 곳은 ADR-070, 서비스의 필드를 등록표로 채우는 것은 ADR-075가 정한다.
실제 데이터베이스에서의 동작은 tests/recommendation/test_router_integration.py가 본다.

- 앱은 create_app()으로 만들고, 관문이 로그인 상태를 찾는 곳(get_login_lookup)에 FakeAuthStore를
  끼운다. 그래서 데이터베이스에 닿지 않는다.
- "가짜 service"(RecordingService)는 app.dependency_overrides[get_position_service]로 끼운다.
  notify가 받은 (책 ID, 사용자의 ID, 위치 알림)을 기록하고, 테스트가 정해 둔 결과를 돌려준다.
  형식, 관문, 응답의 본문을 볼 때 쓴다. 가짜가 돌려주는 후보의 선곡 ID는 테스트가 고정한 값이다.
- "실제 service와 가짜 포트"는 세 저장소의 의존성 함수와 get_object_storage를
  tests/support/recommendation.py의 normal_fakes()의 세 가짜와 FakeObjectStorage로 덮어쓰고,
  get_position_service는 덮어쓰지 않는다. 조립과 관문을 볼 때 쓴다. 선곡 ID는 가짜 저장소가 만든다.
  설정의 DEFAULT_EMBEDDING_MODEL은 m4로 둔다. 기본값(muq-mulan)은 가짜에 없다.
- 기대하는 응답의 JSON은 글자 그대로 적는다. 응답 형식이나 fields_from_refs로 기대값을 만들면 둘이
  함께 틀려도 초록이다.
- 상태를 바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다(API.md 2.4절). 쿠키는 Cookie 헤더로
  직접 붙이고, 본문은 바이트로 적어 보낸다. JSON으로 바꾸는 도구가 큰 정수나 깨진 JSON을 바꾸지
  않게 하기 위해서다.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.books.repository import get_books_repository
from app.core import security
from app.core.config import get_settings
from app.core.gate import get_login_lookup
from app.core.ports import StreamingTrackRef
from app.core.storage import get_object_storage
from app.core.streaming import streaming_fields
from app.main import create_app
from app.music.repository import get_music_repository
from app.playback.repository import get_playback_repository
from app.recommendation.repository import get_recommendation_repository
from app.recommendation.router import get_position_service
from app.recommendation.schemas import PositionRequest, PositionTrack
from app.recommendation.service import (
    Candidate,
    CandidateSegment,
    Keep,
    Play,
    PositionNotice,
    PositionResult,
)
from tests.books.test_router import (
    ADMIN_EMAIL,
    ADMIN_TOKEN,
    LEFT_EMAIL,
    LEFT_TOKEN,
    OPENAPI_PATH,
    SESSION_COOKIE,
    USER_EMAIL,
    USER_TOKEN,
    assert_error,
)
from tests.books.test_router_last_position import assert_validation_error
from tests.support.auth_fakes import FakeAuthStore
from tests.support.imports import imported_modules
from tests.support.music import FAKE_STORAGE_BUCKET, FAKE_STORAGE_HOST, FakeObjectStorage
from tests.support.openapi import documented_errors, mismatches, operation, response_schema
from tests.support.playback import FakeReactionStateReader
from tests.support.recommendation import BOOK_A, BOOK_B, M4, OTHER4, NormalFakes, normal_fakes
from tests.support.settings import TEST_FRONTEND_URL
from tests.support.streaming import ID1, ID2, add_fake_service, fake_ref
from tests.test_main_routes import PUBLIC_ROUTES, STATE_CHANGING_METHODS

pytestmark = pytest.mark.usefixtures("app_env")

ROUTER_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "router.py"

# 문서에 실린 경로의 모양.
PATH = "/api/books/{book_id}/position"

# 부르는 주소.
URL = f"/api/books/{BOOK_A}/position"
MISSING_URL = "/api/books/no-such-book/position"

EVIL_ORIGIN = "https://evil.example"

INT_FIELDS = ("chapter_no", "first_sentence_idx", "last_sentence_idx")
REQUEST_FIELDS = (*INT_FIELDS, "current_recommendation_id")

# 재생 중인 후보의 선곡 ID로 보내는 값.
PLAYING_ID = UUID("8a2f4b1c-3d5e-4f6a-9b7c-0d1e2f3a4b5c")
# 가짜 service가 돌려주는 후보의 선곡 ID. 테스트가 고정한 값이다.
DESIGNATED_ID = UUID("2f6c1d7e-9a4b-4c3d-8e5f-6a7b8c9d0e1f")
EMBEDDING_ID = UUID("c41e7a90-6b2d-4f0a-b1c3-9e8d7f6a5b40")
# 가짜 service가 돌려주는 임베딩 후보의 서명된 주소와 만료 시각. 시각은 마이크로초가 있고 시간대가
# UTC가 아니다(+09:00의 22:00:00.123456은 UTC의 13:00:00.123456이다).
AUDIO_URL = (
    "https://signed.example/audio/track_a.mp3?X-Amz-Expires=3600&X-Amz-Signature=3f9a1c&sig=7"
)
EXPIRES_AT = datetime(2026, 12, 6, 22, 0, 0, 123456, tzinfo=timezone(timedelta(hours=9)))

TRACK_FIELDS = {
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
}
CANDIDATE_FIELDS = {"recommendation_id", "selection_reason", "track"}
# 이 step이 더한 응답과 요청의 형식.
POSITION_SCHEMAS = (
    "PositionRequest",
    "PositionSegment",
    "PositionTrack",
    "PositionCandidate",
    "KeepResponse",
    "PlayResponse",
)

# 경로 파일이 import해도 되는 app/의 모듈(의존 방향, ADR-070).
ALLOWED_APP_MODULES = (
    "app.core",
    "app.books.repository",
    "app.music.repository",
    "app.playback.repository",
    "app.recommendation.repository",
    "app.recommendation.schemas",
    "app.recommendation.service",
)


# --- 가짜 service가 돌려주는 후보와 그 응답 -----------------------------------------------------


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def designated_candidate(
    refs: tuple[StreamingTrackRef, ...] = (StreamingTrackRef(service="spotify", track_id=ID1),),
    *,
    artist: str | None = "Artist A",
) -> Candidate:
    """지정 곡 후보 Song A. 곡 ID, 음원 주소, 만료 시각, 길이, 구간, 라이선스, 저작자 표기가
    없다.
    """
    return Candidate(
        recommendation_id=DESIGNATED_ID,
        selection_reason="designated",
        track_id=None,
        title="Song A",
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


def embedding_candidate() -> Candidate:
    """testcase.md의 "정상 상태"의 track_a의 구간 a1인 임베딩 후보."""
    return Candidate(
        recommendation_id=EMBEDDING_ID,
        selection_reason="embedding",
        track_id="track_a",
        title="Quiet Streets",
        artist="Example Artist",
        refs=(),
        audio_url=AUDIO_URL,
        audio_url_expires_at=EXPIRES_AT,
        duration_ms=180000,
        segment=CandidateSegment(start_ms=0, end_ms=40000),
        license="CC-BY-4.0",
        attribution="Quiet Streets by Example Artist, CC BY 4.0",
        liked=False,
        disliked=False,
    )


# 위 두 후보의 응답. 글자 그대로 적는다.
DESIGNATED_JSON: dict[str, Any] = {
    "recommendation_id": "2f6c1d7e-9a4b-4c3d-8e5f-6a7b8c9d0e1f",
    "selection_reason": "designated",
    "track": {
        "id": None,
        "title": "Song A",
        "artist": "Artist A",
        "spotify_track_id": ID1,
        "audio_url": None,
        "audio_url_expires_at": None,
        "duration_ms": None,
        "segment": None,
        "license": None,
        "attribution": None,
        "liked": False,
        "disliked": False,
    },
}
EMBEDDING_JSON: dict[str, Any] = {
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
        "disliked": False,
    },
}


# --- 준비 -----------------------------------------------------------------------


@dataclass
class RecordingService:
    """가짜 service. notify가 받은 (책 ID, 사용자의 ID, 위치 알림)을 기록하고 result를 돌려준다."""

    result: PositionResult = field(default_factory=Keep)
    calls: list[tuple[str, UUID, PositionNotice]] = field(default_factory=lambda: [])

    async def notify(self, book_id: str, user_id: UUID, notice: PositionNotice) -> PositionResult:
        self.calls.append((book_id, user_id, notice))
        return self.result


@dataclass(frozen=True)
class People:
    """로그인한 사람들의 저장소와, 쿠키마다 그 사람의 ID."""

    store: FakeAuthStore
    user: UUID  # USER_TOKEN의 사람(역할 user)
    admin: UUID  # ADMIN_TOKEN의 사람(역할 admin)


@pytest.fixture
def people() -> People:
    """admin, user인 사람이 로그인한 상태와, 로그인한 뒤에 허용 목록에서 빠진 사람."""
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    ids: dict[str, UUID] = {}
    for email, role, token in (
        (ADMIN_EMAIL, "admin", ADMIN_TOKEN),
        (USER_EMAIL, "user", USER_TOKEN),
        (LEFT_EMAIL, None, LEFT_TOKEN),
    ):
        # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
        if role is not None:
            store.allow(email, role)
        user = store.put_user(email, google_sub=f"sub-{email}")
        store.put_login_session(security.hash_token(token), user.id, expires_at)
        ids[email] = user.id
    return People(store=store, user=ids[USER_EMAIL], admin=ids[ADMIN_EMAIL])


@pytest.fixture
def service() -> RecordingService:
    return RecordingService()


@pytest.fixture
def fake_client(people: People, service: RecordingService) -> Iterator[TestClient]:
    """가짜 service를 끼운 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_position_service] = lambda: service
    with TestClient(app) as client:
        yield client


@pytest.fixture
def fakes() -> NormalFakes:
    """testcase.md의 "정상 상태"를 담은 세 가짜. 선곡 기록은 하나도 없다."""
    return normal_fakes()


@pytest.fixture
def storage() -> FakeObjectStorage:
    """부를 때마다 키와 순번이 든 주소를 돌려주는 가짜 음원 저장소. 세 가짜와 따로 기록한다."""
    return FakeObjectStorage()


@pytest.fixture
def real_app(
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    people: People,
    fakes: NormalFakes,
    storage: FakeObjectStorage,
) -> FastAPI:
    """가짜 포트를 끼운 실제 service의 앱. get_position_service는 덮어쓰지 않는다."""
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", M4)
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_books_repository] = lambda: fakes.scenes
    app.dependency_overrides[get_music_repository] = lambda: fakes.search
    app.dependency_overrides[get_recommendation_repository] = lambda: fakes.store
    app.dependency_overrides[get_object_storage] = lambda: storage
    # 상태 읽기도 가짜로 바꾼다. 바꾸지 않으면 실제 저장소가 데이터베이스에 닿는다.
    app.dependency_overrides[get_playback_repository] = lambda: FakeReactionStateReader()
    return app


@pytest.fixture
def real_client(real_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(real_app) as client:
        yield client


@pytest.fixture
def document(fake_client: TestClient) -> dict[str, Any]:
    return fake_client.get(OPENAPI_PATH).json()


def post(
    client: TestClient,
    content: bytes,
    *,
    url: str = URL,
    token: str | None = USER_TOKEN,
    origin: str | None = TEST_FRONTEND_URL,
) -> httpx.Response:
    """content를 본문으로 url에 POST를 보낸다. token이나 origin이 None이면 그 헤더를 빼고 보낸다."""
    client.cookies.clear()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Cookie"] = f"{SESSION_COOKIE}={token}"
    if origin is not None:
        headers["Origin"] = origin
    return client.post(url, content=content, headers=headers)


def body(chapter_no: int, first: int, last: int, current: UUID | None = None) -> bytes:
    """위치 알림의 본문. 정수는 받은 그대로 적는다(64비트를 넘는 수도)."""
    current_json = "null" if current is None else f'"{current}"'
    return (
        f'{{"chapter_no": {chapter_no}, "first_sentence_idx": {first}, '
        f'"last_sentence_idx": {last}, "current_recommendation_id": {current_json}}}'
    ).encode()


def with_raw(name: str, raw: str) -> bytes:
    """(1, 30, 40, null)의 본문에서 name 필드의 값만 JSON 글자 raw로 바꾼 것."""
    values = {
        "chapter_no": "1",
        "first_sentence_idx": "30",
        "last_sentence_idx": "40",
        "current_recommendation_id": "null",
    }
    values[name] = raw
    return ("{" + ", ".join(f'"{key}": {value}' for key, value in values.items()) + "}").encode()


VALID_BODY = body(1, 30, 40)


def ok_schema(document: Mapping[str, Any]) -> Mapping[str, Any]:
    """이 경로의 200 응답 스키마."""
    return response_schema(document, operation(document, "POST", PATH)["responses"]["200"])


def component(document: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    return document["components"]["schemas"][name]


# --- TC-6.4.28 형식 ----------------------------------------------------------------

WRONG_SHAPES = [
    pytest.param(b"{not json", [""], id="not-json"),
    pytest.param(
        b'{"chapter_no": 1, "first_sentence_idx": 30, "last_sentence_idx": 40}',
        ["current_recommendation_id"],
        id="current-missing",
    ),
    pytest.param(
        b'{"chapter_no": 1, "first_sentence_idx": 30, "current_recommendation_id": null}',
        ["last_sentence_idx"],
        id="last-missing",
    ),
    pytest.param(b"{}", list(REQUEST_FIELDS), id="empty-object"),
    *[
        pytest.param(with_raw(name, raw), [name], id=f"{name}-{label}")
        for name in INT_FIELDS
        for label, raw in (("string", '"1"'), ("true", "true"), ("real", "1.5"))
    ],
    *[
        pytest.param(with_raw("current_recommendation_id", raw), [REQUEST_FIELDS[3]], id=label)
        for label, raw in (
            ("current-abc", '"abc"'),
            ("current-int", "123"),
            ("current-empty", '""'),
        )
    ],
]


@pytest.mark.parametrize(("content", "fields"), WRONG_SHAPES)
def test_body_of_the_wrong_shape_is_a_validation_error_before_the_service(
    fake_client: TestClient, service: RecordingService, content: bytes, fields: list[str]
) -> None:
    """TC-6.4.28. 422가 아니라 400이고, 문자열과 true와 실수를 정수로 바꿔 받지 않는다.

    current_recommendation_id가 빠진 본문을 null로 받지 않고, UUID가 아닌 값을 없는 기록으로 받지
    않는다.
    """
    response = post(fake_client, content)

    assert response.status_code != 422
    assert_validation_error(response, fields)
    assert service.calls == []


RIGHT_SHAPES = [
    pytest.param(VALID_BODY, PositionNotice(1, 30, 40, None), id="current-null"),
    pytest.param(body(1, 30, 40, PLAYING_ID), PositionNotice(1, 30, 40, PLAYING_ID), id="uuid"),
    pytest.param(body(0, 30, 40), PositionNotice(0, 30, 40, None), id="chapter-0"),
    pytest.param(body(-1, 30, 40), PositionNotice(-1, 30, 40, None), id="chapter-negative"),
    pytest.param(
        b'{"chapter_no": 9223372036854775808, "first_sentence_idx": 30, '
        b'"last_sentence_idx": 40, "current_recommendation_id": null}',
        PositionNotice(9223372036854775808, 30, 40, None),
        id="chapter-int64-overflow",
    ),
    pytest.param(body(1, -1, 40), PositionNotice(1, -1, 40, None), id="first-negative"),
]


@pytest.mark.parametrize(("content", "notice"), RIGHT_SHAPES)
def test_body_of_the_right_shape_reaches_the_service_as_sent(
    fake_client: TestClient,
    service: RecordingService,
    people: People,
    content: bytes,
    notice: PositionNotice,
) -> None:
    """TC-6.4.28. 범위의 제약 없이 보낸 값 그대로, 쿠키의 사용자의 ID와 함께 service에 닿는다."""
    response = post(fake_client, content)

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "keep"}
    assert service.calls == [(BOOK_A, people.user, notice)]


def test_current_recommendation_id_reaches_the_service_as_a_uuid(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.28. 선곡 ID는 문자열이 아니라 같은 값의 UUID 객체로 닿는다."""
    response = post(fake_client, body(1, 30, 40, PLAYING_ID))

    assert response.status_code == 200, response.text
    [(_, _, notice)] = service.calls
    assert isinstance(notice.current_recommendation_id, UUID)
    assert notice.current_recommendation_id == PLAYING_ID


def test_user_and_admin_can_both_notify(
    fake_client: TestClient, service: RecordingService, people: People
) -> None:
    """TC-6.4.28. 관문은 역할을 보지 않는다. 각자 자기 ID로 service에 닿는다."""
    user = post(fake_client, VALID_BODY, token=USER_TOKEN)
    admin = post(fake_client, VALID_BODY, token=ADMIN_TOKEN)

    assert user.status_code == 200, user.text
    assert admin.status_code == 200, admin.text
    notice = PositionNotice(1, 30, 40, None)
    assert service.calls == [(BOOK_A, people.user, notice), (BOOK_A, people.admin, notice)]


# --- TC-6.4.29 응답의 본문 ----------------------------------------------------------


def test_keep_is_exactly_the_action(fake_client: TestClient, service: RecordingService) -> None:
    """TC-6.4.29. keep의 본문은 action 하나뿐이다. candidates는 빈 목록으로도 null로도 없다."""
    service.result = Keep()

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "keep"}


def test_play_carries_every_track_field_with_nulls_in_the_services_order(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 후보는 받은 순서 그대로이고, track은 두 후보 모두 계약의 필드를 빠짐없이 가진다.

    지정 곡 후보는 title, artist, spotify_track_id, liked를 뺀 필드가 null이고, 임베딩 후보는
    spotify_track_id가 null이다. 주소는 글자 하나까지 그대로이고, 만료 시각은 UTC의 초 단위로
    Z로 끝난다.
    """
    service.result = Play(candidates=(designated_candidate(), embedding_candidate()))

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    found = response.json()
    assert set(found) == {"action", "candidates"}
    assert found["action"] == "play"
    for candidate in found["candidates"]:
        assert set(candidate) == CANDIDATE_FIELDS
        assert set(candidate["track"]) == TRACK_FIELDS
    assert found == {"action": "play", "candidates": [DESIGNATED_JSON, EMBEDDING_JSON]}


def test_play_keeps_the_order_the_service_gave(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 임베딩 후보가 먼저인 목록도 다시 정렬하지 않고 그 순서로 담는다."""
    service.result = Play(candidates=(embedding_candidate(), designated_candidate()))

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "play", "candidates": [EMBEDDING_JSON, DESIGNATED_JSON]}


def test_designated_artist_without_a_value_is_null_not_missing(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 묶음에 아티스트가 없는 지정 곡 후보는 "artist": null이며 필드가 빠지지 않는다."""
    service.result = Play(candidates=(designated_candidate(artist=None),))

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    [candidate] = response.json()["candidates"]
    assert "artist" in candidate["track"]
    assert candidate == {
        **DESIGNATED_JSON,
        "track": {**DESIGNATED_JSON["track"], "artist": None},
    }


def test_play_without_candidates_is_an_empty_list(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 후보가 없으면 candidates는 빈 목록이다."""
    service.result = Play(candidates=())

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "play", "candidates": []}


def test_service_field_is_filled_from_the_registry_not_from_the_first_ref(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 표에 없는 서비스의 쌍이 앞에 있어도 spotify_track_id는 그 서비스의 곡 ID다.

    표에 없는 서비스의 쌍만 있는 후보는 spotify_track_id가 null이고 오류가 아니다. 쌍의 첫 값을
    꺼내 담는 구현은 f123을 담는다.
    """
    service.result = Play(
        candidates=(
            designated_candidate((fake_ref("f123"), spotify(ID1))),
            designated_candidate((fake_ref("f123"),)),
        )
    )

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    first, second = response.json()["candidates"]
    assert first == DESIGNATED_JSON
    assert second == {
        **DESIGNATED_JSON,
        "track": {**DESIGNATED_JSON["track"], "spotify_track_id": None},
    }
    assert "f123" not in response.text
    assert "fake_track_id" not in response.text


def test_second_spotify_ref_does_not_replace_the_first(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-6.4.29. 한 서비스의 쌍이 둘이면 fields_from_refs가 정한 대로 앞의 것이 값이다."""
    service.result = Play(candidates=(designated_candidate((spotify(ID1), spotify(ID2))),))

    response = post(fake_client, VALID_BODY)

    assert response.status_code == 200, response.text
    [candidate] = response.json()["candidates"]
    assert candidate["track"]["spotify_track_id"] == ID1


def test_both_bodies_match_the_documented_200_and_mixed_shapes_do_not(
    fake_client: TestClient, service: RecordingService, document: dict[str, Any]
) -> None:
    """TC-6.4.29. keep과 play의 실제 본문이 문서의 200 스키마에 맞는다.

    두 모양을 섞은 본문(candidates를 담은 keep, candidates가 없는 play)은 어긋난 곳이 있다.
    """
    schema = ok_schema(document)
    service.result = Keep()
    keep = post(fake_client, VALID_BODY).json()
    service.result = Play(candidates=(designated_candidate(), embedding_candidate()))
    play = post(fake_client, VALID_BODY).json()

    assert mismatches(document, schema, keep) == []
    assert mismatches(document, schema, play) == []
    assert mismatches(document, schema, {"action": "keep", "candidates": []}) != []
    assert mismatches(document, schema, {"action": "play"}) != []


# --- TC-6.4.30 관문과 출처 확인 -----------------------------------------------------

# 관문이나 출처 확인에서 거절되는 요청: (주소, 본문, 쿠키, Origin, 상태, code).
REJECTED = [
    pytest.param(
        URL, VALID_BODY, None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="no-cookie"
    ),
    pytest.param(URL, VALID_BODY, LEFT_TOKEN, TEST_FRONTEND_URL, 403, "NOT_ALLOWED", id="left"),
    pytest.param(URL, VALID_BODY, USER_TOKEN, None, 403, "ORIGIN_MISMATCH", id="no-origin"),
    pytest.param(
        URL, VALID_BODY, USER_TOKEN, EVIL_ORIGIN, 403, "ORIGIN_MISMATCH", id="evil-origin"
    ),
    pytest.param(
        MISSING_URL,
        VALID_BODY,
        None,
        TEST_FRONTEND_URL,
        401,
        "NOT_AUTHENTICATED",
        id="missing-book-no-cookie",
    ),
    # 형식이 틀린 본문. 깨진 JSON을 빼지 않는다. 타입만 틀린 본문은 본문을 매개변수로 받는 틀린
    # 구현에서도 401이므로, 그것만으로는 관문이 먼저인지 알 수 없다.
    pytest.param(
        URL, b"{not json", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="broken-json"
    ),
    pytest.param(URL, b"", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-body"),
    pytest.param(
        URL,
        b'{"chapter_no": "1", "first_sentence_idx": 0, "last_sentence_idx": 0, '
        b'"current_recommendation_id": null}',
        None,
        TEST_FRONTEND_URL,
        401,
        "NOT_AUTHENTICATED",
        id="wrong-type-only",
    ),
    pytest.param(URL, b"{}", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-object"),
    pytest.param(
        URL, b"{not json", LEFT_TOKEN, TEST_FRONTEND_URL, 403, "NOT_ALLOWED", id="left-broken-json"
    ),
]


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_gate_and_origin_check_come_before_the_body_and_the_service(
    fake_client: TestClient,
    service: RecordingService,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-6.4.30. 없는 책도 404가 아니라, 형식이 틀린 본문도 400이 아니라 관문의 응답이다."""
    response = post(fake_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert service.calls == []


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_rejected_requests_reach_no_port(
    real_client: TestClient,
    fakes: NormalFakes,
    storage: FakeObjectStorage,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-6.4.30. 관문에서 거절된 요청은 세 저장소도 음원 저장소도 부르지 않는다."""
    response = post(real_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert fakes.calls == []
    assert storage.calls == []


# --- TC-6.4.31 문서 --------------------------------------------------------------


def test_route_is_documented_with_post_only_and_exactly_its_responses(
    document: dict[str, Any],
) -> None:
    """TC-6.4.31. 응답은 200, 400, 401, 403, 404, 500이고 422는 없다."""
    assert set(document["paths"][PATH]) == {"post"}
    responses = operation(document, "POST", PATH)["responses"]
    assert set(responses) == {"200", "400", "401", "403", "404", "500"}


def test_route_documents_exactly_the_errors_it_can_return(document: dict[str, Any]) -> None:
    """TC-6.4.31. 관문, 출처 확인, 형식과 범위의 400, 없는 책과 챕터의 404, 500."""
    assert documented_errors(document, "POST", PATH) == {
        400: {"VALIDATION_ERROR"},
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
        500: {"INTERNAL_ERROR"},
    }


def test_ok_is_documented_as_two_shapes_split_by_action(document: dict[str, Any]) -> None:
    """TC-6.4.31. 200은 KeepResponse와 PlayResponse의 oneOf이고 action으로 갈린다.

    keep의 모양에는 candidates가 없다. 두 모양을 하나로 합쳐 candidates를 선택 필드로 실으면
    프론트엔드가 만든 타입에서 keep에도 candidates가 생긴다.
    """
    schema = ok_schema(document)

    assert "anyOf" not in schema
    assert sorted(branch["$ref"] for branch in schema["oneOf"]) == [
        "#/components/schemas/KeepResponse",
        "#/components/schemas/PlayResponse",
    ]
    assert schema["discriminator"] == {
        "propertyName": "action",
        "mapping": {
            "keep": "#/components/schemas/KeepResponse",
            "play": "#/components/schemas/PlayResponse",
        },
    }
    keep = component(document, "KeepResponse")
    play = component(document, "PlayResponse")
    assert set(keep["properties"]) == {"action"}
    assert "candidates" not in keep["properties"]
    assert set(keep["required"]) == {"action"}
    assert keep["properties"]["action"]["const"] == "keep"
    assert set(play["properties"]) == {"action", "candidates"}
    assert set(play["required"]) == {"action", "candidates"}
    assert play["properties"]["action"]["const"] == "play"
    assert play["properties"]["candidates"] == {
        "type": "array",
        "items": {"$ref": "#/components/schemas/PositionCandidate"},
        "title": "Candidates",
    }


def test_candidate_and_track_document_exactly_the_contract_fields_as_required(
    document: dict[str, Any],
) -> None:
    """TC-6.4.31. 후보와 track의 필드가 계약 그대로이고 모두 required다.

    audio_url_expires_at은 date-time 형식의 문자열이거나 null이다.
    """
    candidate = component(document, "PositionCandidate")
    track = component(document, "PositionTrack")

    assert set(candidate["properties"]) == CANDIDATE_FIELDS
    assert set(candidate["required"]) == CANDIDATE_FIELDS
    assert candidate["properties"]["track"] == {"$ref": "#/components/schemas/PositionTrack"}
    assert set(track["properties"]) == TRACK_FIELDS
    assert set(track["required"]) == TRACK_FIELDS
    expires = track["properties"]["audio_url_expires_at"]
    assert sorted(expires["anyOf"], key=str) == sorted(
        [{"type": "string", "format": "date-time"}, {"type": "null"}], key=str
    )


def test_request_body_is_documented_as_the_position_request(document: dict[str, Any]) -> None:
    """TC-6.4.31. 요청 본문은 필수이고 PositionRequest를 가리킨다.

    네 필드가 required이고, 세 정수는 범위의 제약이 없는 integer다.
    """
    request_body = operation(document, "POST", PATH)["requestBody"]

    assert request_body["required"] is True
    assert request_body["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/PositionRequest"}}
    }
    schema = component(document, "PositionRequest")
    assert schema == PositionRequest.model_json_schema()
    assert set(schema["required"]) == set(REQUEST_FIELDS)
    assert set(schema["properties"]) == set(REQUEST_FIELDS)
    for name in INT_FIELDS:
        field_schema = schema["properties"][name]
        assert field_schema["type"] == "integer", name
        assert "minimum" not in field_schema, name
        assert "exclusiveMinimum" not in field_schema, name


def test_new_schemas_keep_their_names_without_a_module_path(document: dict[str, Any]) -> None:
    """TC-6.4.31. 여섯 형식이 그 이름 그대로 있고, 모듈 경로가 붙은 이름이 없다."""
    names = set(document["components"]["schemas"])

    assert set(POSITION_SCHEMAS) <= names
    assert not [name for name in names if name.startswith("app__")]


def test_route_is_not_public_and_changes_state() -> None:
    """TC-6.4.31. 공개 경로의 목록에 없고, 상태를 바꾸는 메서드다.

    그래서 tests/test_main_routes.py의 두 검사(로그인 요구, 출처 확인)가 이 경로를 저절로 본다.
    """
    assert ("POST", PATH) not in PUBLIC_ROUTES
    assert "POST" in STATE_CHANGING_METHODS


# --- TC-6.4.13 등록표와 응답 형식 --------------------------------------------------


def track_fields_missing_from_the_response() -> list[str]:
    """등록표의 필드 가운데 응답의 track 형식(PositionTrack)에 없는 것. 표의 순서다."""
    return [name for name in streaming_fields() if name not in PositionTrack.model_fields]


def test_every_registry_field_is_a_track_field() -> None:
    """TC-6.4.13. 등록표의 필드 이름마다 같은 이름의 필드가 track에 있다."""
    # 전제: 표에 줄이 있다. 비어 있으면 이 검사는 언제나 초록이다.
    assert streaming_fields()
    assert track_fields_missing_from_the_response() == []


def test_registry_row_without_a_track_field_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """TC-6.4.13. 표에 줄을 더하면서 track에 필드를 더하지 않으면 검사가 그 필드를 알린다."""
    add_fake_service(monkeypatch)

    assert track_fields_missing_from_the_response() == ["fake_track_id"]


# --- 조립 (실제 service와 가짜 포트) ------------------------------------------------


def signed_url(key: str, no: int) -> str:
    """FakeObjectStorage가 no번째로 서명한 key의 주소."""
    return f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{key}?X-Amz-Signature=fake-signature-{no}"


def test_play_is_assembled_from_the_three_stores_and_the_audio_storage(
    real_client: TestClient, fakes: NormalFakes, storage: FakeObjectStorage, people: People
) -> None:
    """s2가 걸친 (30, 40)은 지정 곡 둘(Song A, Song C)과 b1, a2, a1의 play다.

    경로가 조립한 service가 덮어쓴 세 저장소와 음원 저장소를 부른다. 저장하는 사용자는 쿠키의
    사용자이고, 응답의 선곡 ID는 가짜 저장소가 만든 값이다.
    """
    response = post(real_client, VALID_BODY)

    assert response.status_code == 200, response.text
    found = response.json()
    assert found["action"] == "play"
    candidates = found["candidates"]
    assert [
        (
            c["selection_reason"],
            c["track"]["title"],
            c["track"]["spotify_track_id"],
            c["track"]["id"],
            c["track"]["segment"],
            c["track"]["audio_url"],
        )
        for c in candidates
    ] == [
        ("designated", "Song A", ID1, None, None, None),
        ("designated", "Song C", ID2, None, None, None),
        (
            "embedding",
            "Moonlight Sonata",
            None,
            "track_b",
            {"start_ms": 10000, "end_ms": 70000},
            signed_url("audio/track_b.mp3", 1),
        ),
        (
            "embedding",
            "Quiet Streets",
            None,
            "track_a",
            {"start_ms": 40000, "end_ms": 95000},
            signed_url("audio/track_a.mp3", 2),
        ),
        (
            "embedding",
            "Quiet Streets",
            None,
            "track_a",
            {"start_ms": 0, "end_ms": 40000},
            signed_url("audio/track_a.mp3", 3),
        ),
    ]
    [issued] = fakes.store.issued
    assert [c["recommendation_id"] for c in candidates] == [str(rid) for rid in issued]
    assert [call[0] for call in fakes.calls] == [
        "find_scenes",
        "find_embedding_model_id",
        "get_scene_vector",
        "search_segments",
        "save_candidates",
    ]
    [save] = [call for call in fakes.calls if call[0] == "save_candidates"]
    assert save[1] == people.user
    assert save[2] == fakes.scene_ids["s2"]
    assert storage.calls == [
        ("sign_get_url", "audio/track_b.mp3"),
        ("sign_get_url", "audio/track_a.mp3"),
        ("sign_get_url", "audio/track_a.mp3"),
    ]


def test_range_without_a_scene_is_keep(
    real_client: TestClient, fakes: NormalFakes, storage: FakeObjectStorage
) -> None:
    """장면이 없는 (50, 59)는 본문이 정확히 keep이다."""
    response = post(real_client, body(1, 50, 59))

    assert response.status_code == 200, response.text
    assert response.json() == {"action": "keep"}
    assert [call[0] for call in fakes.calls] == ["find_scenes"]
    assert storage.calls == []


def test_top_k_comes_from_the_settings(
    real_client: TestClient, fakes: NormalFakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RECOMMENDATION_TOP_K가 2이면 벡터 검색이 받은 k가 2이고 임베딩 후보가 둘이다."""
    monkeypatch.setenv("RECOMMENDATION_TOP_K", "2")
    get_settings.cache_clear()

    response = post(real_client, VALID_BODY)

    assert response.status_code == 200, response.text
    [search] = [call for call in fakes.calls if call[0] == "search_segments"]
    assert search[3] == 2
    reasons = [c["selection_reason"] for c in response.json()["candidates"]]
    assert reasons == ["designated", "designated", "embedding", "embedding"]


def test_default_embedding_model_comes_from_the_settings(
    real_client: TestClient, fakes: NormalFakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DEFAULT_EMBEDDING_MODEL이 other4이면 저장소에서 찾는 모델의 이름이 other4다."""
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", OTHER4)
    get_settings.cache_clear()

    response = post(real_client, VALID_BODY)

    assert response.status_code == 200, response.text
    finds = [call for call in fakes.calls if call[0] == "find_embedding_model_id"]
    assert finds == [("find_embedding_model_id", OTHER4)]
    [save] = [call for call in fakes.calls if call[0] == "save_candidates"]
    assert save[3] == fakes.model_ids[OTHER4]


def test_settings_are_read_for_each_request(
    real_client: TestClient, fakes: NormalFakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """설정을 바꾸면 다음 요청부터 그 값이다. 값을 모듈이나 앱에 담아 두지 않는다.

    두 번째 요청은 other4의 벡터가 있는 book_b의 t1이 걸친 (0, 10)이다. 그래야 other4로도 벡터
    검색까지 간다.
    """
    first = post(real_client, VALID_BODY)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", "1")
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", OTHER4)
    get_settings.cache_clear()
    second = post(real_client, body(1, 0, 10), url=f"/api/books/{BOOK_B}/position")

    assert (first.status_code, second.status_code) == (200, 200), second.text
    finds = [call[1] for call in fakes.calls if call[0] == "find_embedding_model_id"]
    assert finds == [M4, OTHER4]
    searches = [(call[2], call[3]) for call in fakes.calls if call[0] == "search_segments"]
    assert searches == [(fakes.model_ids[M4], 10), (fakes.model_ids[OTHER4], 1)]


# --- 구조 ------------------------------------------------------------------------


def test_router_does_not_name_any_streaming_service() -> None:
    """경로 파일에는 spotify라는 낱말이 없다(코드, 주석, 독스트링, 대소문자 무시, ADR-075)."""
    assert ROUTER_PATH.is_file()
    assert "spotify" not in ROUTER_PATH.read_text(encoding="utf-8").lower()


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(f"{package}.")


def test_router_imports_only_the_allowed_app_modules() -> None:
    """경로 파일이 import하는 app/의 모듈은 공통 층, 세 폴더의 저장소, 같은 폴더의 셋뿐이다."""
    imported = imported_modules(ROUTER_PATH)
    app_modules = {name for name in imported if is_within(name, "app")}

    # 전제: 실제로 세 폴더의 저장소를 가져온다.
    assert {
        "app.books.repository",
        "app.music.repository",
        "app.recommendation.repository",
    } <= app_modules
    outside = sorted(
        name
        for name in app_modules
        if not any(is_within(name, allowed) for allowed in ALLOWED_APP_MODULES)
    )
    assert outside == []
    for forbidden in ("app.adapters", "app.spotify", "app.books.service", "app.admin"):
        assert not [name for name in imported if is_within(name, forbidden)], forbidden
    assert not [name for name in imported if is_within(name, "sqlalchemy")]
