"""반응 기록의 경로(POST /api/recommendations/{id}/events, app/playback/router.py)의 단위 테스트.

docs/backlog/epic-7/testcase.md의 TC-7.3.5(본문의 형식), TC-7.3.6(경로의 id와 없는 기록),
TC-7.3.7(관문과 출처 확인), TC-7.3.8(문서)과, 경로가 service를 조립하는 방법, 경로 파일의 import를
확인한다. 계약은 docs/API.md 2.2절 ~ 2.4절과 4.8절이고, 본문을 관문 뒤에 읽는 방식은 ADR-076,
구현체를 넣는 곳은 ADR-078, 문서에 싣는 오류는 ADR-052가 정한다. 실제 데이터베이스에서의 동작은
tests/playback/test_router_integration.py가 본다.

- 앱은 create_app()으로 만들고, 관문이 로그인 상태를 찾는 곳(get_login_lookup)에 FakeAuthStore를
  끼운다. 그래서 데이터베이스에 닿지 않는다. USER_TOKEN의 사람은 ID가 READER_ID인 reader다.
- "가짜 service"(RecordingService)는 app.dependency_overrides[get_reaction_service]로 끼운다.
  record가 받은 (선곡 ID, 사용자의 ID, 반응)을 기록하고, 테스트가 정하면 예외를 올린다. 형식, 관문,
  문서를 볼 때 쓴다.
- "실제 service와 가짜 포트"는 두 저장소의 의존성 함수(get_recommendation_repository,
  get_playback_repository)를 tests/support/playback.py의 normal_reaction_fakes()의 두 가짜로
  덮어쓰고, get_reaction_service는 덮어쓰지 않는다. 조립과 관문을 볼 때 쓴다.
- 상태를 바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다(API.md 2.4절). 쿠키는 Cookie 헤더로
  직접 붙이고, 본문은 바이트로 적어 보낸다. JSON으로 바꾸는 도구가 큰 정수나 깨진 JSON을 바꾸지
  않게 하기 위해서다.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import security
from app.core.errors import NOT_FOUND
from app.core.gate import get_login_lookup
from app.core.ports import ReactionType, UserRecord
from app.main import create_app
from app.playback.repository import get_playback_repository
from app.playback.router import get_reaction_service
from app.playback.schemas import ReactionRequest
from app.playback.service import Reaction
from app.recommendation.repository import get_recommendation_repository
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
from tests.support.openapi import documented_errors, operation
from tests.support.playback import (
    REACTION_TYPES,
    NormalReactionFakes,
    fake_recommendation_id,
    normal_reaction_fakes,
)
from tests.support.recommendation import READER_ID
from tests.support.settings import TEST_FRONTEND_URL
from tests.test_main_routes import EXPECTED_ROUTES, PUBLIC_ROUTES, STATE_CHANGING_METHODS

pytestmark = pytest.mark.usefixtures("app_env")

ROUTER_PATH = Path(__file__).resolve().parents[2] / "app" / "playback" / "router.py"

# 문서에 실린 경로의 모양.
PATH = "/api/recommendations/{id}/events"

# 가짜의 선곡 기록 rb1(reader의 track_b, b1)과 ro1(other의 track_a, a1)의 선곡 ID.
RB1 = fake_recommendation_id("rb1")
RO1 = fake_recommendation_id("ro1")


def events_url(recommendation_id: UUID | str) -> str:
    return f"/api/recommendations/{recommendation_id}/events"


URL = events_url(RB1)

EVIL_ORIGIN = "https://evil.example"

POSITION_MAX = 2147483647

# 경로 파일이 import해도 되는 app/의 모듈(의존 방향, ADR-078).
ALLOWED_APP_MODULES = (
    "app.core",
    "app.recommendation.repository",
    "app.playback.repository",
    "app.playback.schemas",
    "app.playback.service",
)


# --- 준비 -----------------------------------------------------------------------


@dataclass
class RecordingService:
    """가짜 service. record가 받은 (선곡 ID, 사용자의 ID, 반응)을 기록하고, error를 올린다.

    error가 None이면 올리지 않는다.
    """

    error: Exception | None = None
    calls: list[tuple[UUID, UUID, Reaction]] = field(default_factory=lambda: [])

    async def record(self, recommendation_id: UUID, user_id: UUID, reaction: Reaction) -> None:
        self.calls.append((recommendation_id, user_id, reaction))
        if self.error is not None:
            raise self.error


@dataclass(frozen=True)
class People:
    """로그인한 사람들의 저장소와, 쿠키마다 그 사람의 ID."""

    store: FakeAuthStore
    user: UUID  # USER_TOKEN의 사람(역할 user). READER_ID다.
    admin: UUID  # ADMIN_TOKEN의 사람(역할 admin)


@pytest.fixture
def people() -> People:
    """admin과 reader(user)가 로그인한 상태와, 로그인한 뒤에 허용 목록에서 빠진 사람.

    reader의 ID를 READER_ID로 둔다. 가짜 대상 찾기(normal_reaction_fakes)가 reader의 기록을 그
    ID로 쥐고 있기 때문이다.
    """
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
    store.allow(ADMIN_EMAIL, "admin")
    store.allow(USER_EMAIL, "user")
    admin = store.put_user(ADMIN_EMAIL, google_sub=f"sub-{ADMIN_EMAIL}")
    store.users[READER_ID] = UserRecord(
        id=READER_ID, email=USER_EMAIL, google_sub=f"sub-{USER_EMAIL}", display_name=None
    )
    left = store.put_user(LEFT_EMAIL, google_sub=f"sub-{LEFT_EMAIL}")
    for token, user_id in ((ADMIN_TOKEN, admin.id), (USER_TOKEN, READER_ID), (LEFT_TOKEN, left.id)):
        store.put_login_session(security.hash_token(token), user_id, expires_at)
    return People(store=store, user=READER_ID, admin=admin.id)


@pytest.fixture
def service() -> RecordingService:
    return RecordingService()


@pytest.fixture
def fake_client(people: People, service: RecordingService) -> Iterator[TestClient]:
    """가짜 service를 끼운 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_reaction_service] = lambda: service
    with TestClient(app) as client:
        yield client


@pytest.fixture
def fakes() -> NormalReactionFakes:
    """testcase.md의 "정상 상태"의 선곡 기록을 담은 가짜 대상 찾기와 가짜 저장소."""
    return normal_reaction_fakes()


@pytest.fixture
def real_app(people: People, fakes: NormalReactionFakes) -> FastAPI:
    """가짜 포트를 끼운 실제 service의 앱. get_reaction_service는 덮어쓰지 않는다."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_recommendation_repository] = lambda: fakes.targets
    app.dependency_overrides[get_playback_repository] = lambda: fakes.store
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


def body(reaction_type: str, position_ms: int) -> bytes:
    """반응의 본문. 정수는 받은 그대로 적는다."""
    return f'{{"type": "{reaction_type}", "position_ms": {position_ms}}}'.encode()


def with_raw(name: str, raw: str) -> bytes:
    """("liked", 58200)의 본문에서 name 필드의 값만 JSON 글자 raw로 바꾼 것."""
    values = {"type": '"liked"', "position_ms": "58200"}
    values[name] = raw
    return ("{" + ", ".join(f'"{key}": {value}' for key, value in values.items()) + "}").encode()


VALID_BODY = body("liked", 58200)


def component(document: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    return document["components"]["schemas"][name]


def assert_no_content(response: httpx.Response) -> None:
    """본문이 없는 204다."""
    assert response.status_code == 204, response.text
    assert response.content == b""


# --- TC-7.3.5 본문의 형식 ------------------------------------------------------------

WRONG_BODIES = [
    # 본문의 모양 다섯.
    pytest.param(b"{not json", [""], id="not-json"),
    pytest.param(b"{}", ["type", "position_ms"], id="empty-object"),
    pytest.param(b'{"type": "liked"}', ["position_ms"], id="type-only"),
    pytest.param(b'{"position_ms": 58200}', ["type"], id="position-only"),
    pytest.param(b'["liked", 58200]', [""], id="list"),
    # type 여섯. 대소문자가 다른 값, 계약에 없는 값, 빈 문자열, null, 문자열이 아닌 값이다.
    *[
        pytest.param(with_raw("type", raw), ["type"], id=f"type-{label}")
        for label, raw in (
            ("upper", '"LIKED"'),
            ("like", '"like"'),
            ("paused", '"paused"'),
            ("empty", '""'),
            ("null", "null"),
            ("int", "1"),
        )
    ],
    # position_ms 일곱. 정수가 아닌 값 넷과 범위 밖의 정수 셋이다.
    *[
        pytest.param(with_raw("position_ms", raw), ["position_ms"], id=f"position-{label}")
        for label, raw in (
            ("string", '"1"'),
            ("true", "true"),
            ("real", "1.5"),
            ("null", "null"),
            ("negative", "-1"),
            ("int32-overflow", "2147483648"),
            ("int64-overflow", "9223372036854775808"),
        )
    ],
]


def test_wrong_bodies_cover_the_testcase() -> None:
    """전제: testcase.md의 틀린 본문 열여덟(모양 다섯, type 여섯, position_ms 일곱)이 모두 있다."""
    assert len(WRONG_BODIES) == 5 + 6 + 7


@pytest.mark.parametrize(("content", "fields"), WRONG_BODIES)
def test_body_of_the_wrong_shape_is_a_validation_error_before_the_service(
    fake_client: TestClient, service: RecordingService, content: bytes, fields: list[str]
) -> None:
    """TC-7.3.5. 422가 아니라 400이고, field가 틀린 필드의 이름이며, service가 불리지 않는다.

    문자열과 true를 정수로 바꿔 받지 않고, type의 대소문자를 가리며, 상한을 넘는 정수를 받지 않는다.
    """
    response = post(fake_client, content)

    assert response.status_code != 422
    assert_validation_error(response, fields)
    assert service.calls == []


RIGHT_BODIES = [
    *[
        pytest.param(body(reaction_type, position), reaction_type, position, id=f"{label}")
        for reaction_type in REACTION_TYPES
        for label, position in ((f"{reaction_type}-0", 0), (f"{reaction_type}-max", POSITION_MAX))
    ],
    *[
        pytest.param(
            f'{{"type": "{reaction_type}", "position_ms": 58200, "note": "x"}}'.encode(),
            reaction_type,
            58200,
            id=f"{reaction_type}-unknown-field",
        )
        for reaction_type in REACTION_TYPES
    ],
]


@pytest.mark.parametrize(("content", "reaction_type", "position_ms"), RIGHT_BODIES)
def test_body_of_the_right_shape_reaches_the_service_as_sent(
    fake_client: TestClient,
    service: RecordingService,
    people: People,
    content: bytes,
    reaction_type: ReactionType,
    position_ms: int,
) -> None:
    """TC-7.3.5. 보낸 값 그대로 쿠키의 사용자의 ID와 함께 service에 닿고, 본문이 없는 204다.

    모르는 필드는 무시한다.
    """
    response = post(fake_client, content)

    assert_no_content(response)
    assert service.calls == [
        (RB1, people.user, Reaction(type=reaction_type, position_ms=position_ms))
    ]


def test_recommendation_id_reaches_the_service_as_a_uuid(
    fake_client: TestClient, service: RecordingService
) -> None:
    """TC-7.3.5. 선곡 ID는 주소의 글자가 아니라 같은 값의 UUID 객체로 닿는다."""
    response = post(fake_client, VALID_BODY)

    assert_no_content(response)
    [(recommendation_id, _, _)] = service.calls
    assert isinstance(recommendation_id, UUID)
    assert recommendation_id == RB1


# --- TC-7.3.6 경로의 id와 없는 기록 ---------------------------------------------------

WRONG_IDS = [
    pytest.param("abc", id="abc"),
    pytest.param("123", id="number"),
    pytest.param(str(RB1)[:-1], id="uuid-without-last-char"),
    pytest.param(f"{RB1}x", id="uuid-with-x"),
]


@pytest.mark.parametrize("recommendation_id", WRONG_IDS)
def test_id_that_is_not_a_uuid_is_a_validation_error_not_a_missing_record(
    fake_client: TestClient, service: RecordingService, recommendation_id: str
) -> None:
    """TC-7.3.6. 400 VALIDATION_ERROR이고 field는 id다. 없는 기록의 404로 보지 않는다."""
    response = post(fake_client, VALID_BODY, url=events_url(recommendation_id))

    assert_validation_error(response, ["id"])
    assert service.calls == []


@pytest.mark.parametrize(
    ("content", "fields"),
    [
        pytest.param(b"{not json", [""], id="not-json"),
        pytest.param(body("liked", -1), ["position_ms"], id="negative-position"),
    ],
)
def test_wrong_id_and_wrong_body_together_are_a_validation_error_of_the_body(
    fake_client: TestClient, service: RecordingService, content: bytes, fields: list[str]
) -> None:
    """TC-7.3.6. id도 본문도 틀린 요청은 400이고, detail에는 본문의 항목만 있고 id는 없다.

    API.md 4.8절이 이 동작을 적고 있다. 본문을 읽는 의존성(json_body)이 경로의 매개변수보다 먼저
    풀리기 때문이다(ADR-076).
    """
    response = post(fake_client, content, url=events_url("abc"))

    assert_validation_error(response, fields)
    assert service.calls == []


def test_missing_record_is_not_found_in_the_common_format(
    fake_client: TestClient, service: RecordingService, people: People
) -> None:
    """TC-7.3.6. service가 올린 NOT_FOUND는 API.md 2.3절의 형식의 404다."""
    service.error = NOT_FOUND.error()

    response = post(fake_client, VALID_BODY)

    assert_error(response, 404, "NOT_FOUND")
    assert service.calls == [(RB1, people.user, Reaction(type="liked", position_ms=58200))]


# --- TC-7.3.7 관문과 출처 확인 -----------------------------------------------------------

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
    # 형식이 틀린 id와 본문. 깨진 JSON을 빼지 않는다. 타입만 틀린 본문은 본문을 매개변수로 받는 틀린
    # 구현에서도 401이므로, 그것만으로는 관문이 먼저인지 알 수 없다.
    pytest.param(
        events_url("abc"),
        VALID_BODY,
        None,
        TEST_FRONTEND_URL,
        401,
        "NOT_AUTHENTICATED",
        id="wrong-id-no-cookie",
    ),
    pytest.param(
        URL, b"{not json", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="broken-json"
    ),
    pytest.param(URL, b"", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-body"),
    pytest.param(URL, b"{}", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-object"),
    pytest.param(
        URL, b"{not json", LEFT_TOKEN, TEST_FRONTEND_URL, 403, "NOT_ALLOWED", id="left-broken-json"
    ),
    pytest.param(
        events_url("abc"),
        b"{not json",
        LEFT_TOKEN,
        TEST_FRONTEND_URL,
        403,
        "NOT_ALLOWED",
        id="left-wrong-id-broken-json",
    ),
]


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_gate_and_origin_check_come_before_the_id_the_body_and_the_service(
    fake_client: TestClient,
    service: RecordingService,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-7.3.7. 틀린 id와 틀린 본문도 400이 아니라 관문의 응답이고, service가 불리지 않는다."""
    response = post(fake_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert service.calls == []


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_rejected_requests_reach_no_port(
    real_client: TestClient,
    fakes: NormalReactionFakes,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-7.3.7. 관문에서 거절된 요청은 대상 찾기도 저장소도 부르지 않는다."""
    response = post(real_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert fakes.calls == []


def test_admin_can_send_a_reaction_of_their_own(
    fake_client: TestClient, service: RecordingService, people: People
) -> None:
    """TC-7.3.7. 관문은 역할을 보지 않는다. admin도 자기 ID로 service에 닿고 204다."""
    response = post(fake_client, VALID_BODY, token=ADMIN_TOKEN)

    assert_no_content(response)
    assert service.calls == [(RB1, people.admin, Reaction(type="liked", position_ms=58200))]


# --- TC-7.3.8 문서 ----------------------------------------------------------------


def test_route_is_documented_with_post_only_and_exactly_its_responses(
    document: dict[str, Any],
) -> None:
    """TC-7.3.8. 응답은 204, 400, 401, 403, 404, 500이고 200과 422는 없다. 204에는 내용이 없다."""
    assert set(document["paths"][PATH]) == {"post"}
    responses = operation(document, "POST", PATH)["responses"]
    assert set(responses) == {"204", "400", "401", "403", "404", "500"}
    assert "content" not in responses["204"]


def test_route_documents_exactly_the_errors_it_can_return(document: dict[str, Any]) -> None:
    """TC-7.3.8. 관문, 출처 확인, 형식의 400, 없는 기록의 404, 500."""
    assert documented_errors(document, "POST", PATH) == {
        400: {"VALIDATION_ERROR"},
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
        500: {"INTERNAL_ERROR"},
    }


def test_path_id_is_documented_as_a_required_uuid(document: dict[str, Any]) -> None:
    """TC-7.3.8. 경로의 매개변수는 id 하나이며, UUID 형식의 문자열이고 필수다."""
    parameters = operation(document, "POST", PATH).get("parameters", [])

    assert [(parameter["name"], parameter["in"]) for parameter in parameters] == [("id", "path")]
    [parameter] = parameters
    assert parameter["required"] is True
    assert parameter["schema"]["type"] == "string"
    assert parameter["schema"]["format"] == "uuid"


def test_request_body_is_documented_as_the_reaction_request(document: dict[str, Any]) -> None:
    """TC-7.3.8. 요청 본문은 필수이고 ReactionRequest를 가리킨다.

    두 필드가 required이고, type은 여섯 값의 enum, position_ms는 0 이상 2147483647 이하의
    integer다.
    """
    request_body = operation(document, "POST", PATH)["requestBody"]

    assert request_body["required"] is True
    assert request_body["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/ReactionRequest"}}
    }
    schema = component(document, "ReactionRequest")
    assert schema == ReactionRequest.model_json_schema()
    assert set(schema["properties"]) == {"type", "position_ms"}
    assert set(schema["required"]) == {"type", "position_ms"}
    type_schema = schema["properties"]["type"]
    assert type_schema["type"] == "string"
    assert sorted(type_schema["enum"]) == sorted(REACTION_TYPES)
    position = schema["properties"]["position_ms"]
    assert position["type"] == "integer"
    assert position["minimum"] == 0
    assert position["maximum"] == POSITION_MAX
    assert "exclusiveMinimum" not in position
    assert "exclusiveMaximum" not in position


def test_schema_names_have_no_module_path(document: dict[str, Any]) -> None:
    """TC-7.3.8. ReactionRequest가 그 이름 그대로 있고, 모듈 경로가 붙은 이름이 없다."""
    names = set(document["components"]["schemas"])

    assert "ReactionRequest" in names
    assert not [name for name in names if name.startswith("app__")]


def test_route_is_not_public_and_changes_state() -> None:
    """TC-7.3.8. 공개 경로의 목록에 없고, 앱의 경로 목록에 있으며, 상태를 바꾸는 메서드다.

    그래서 tests/test_main_routes.py의 두 검사(로그인 요구, 출처 확인)가 이 경로를 본다.
    """
    assert ("POST", PATH) not in PUBLIC_ROUTES
    assert ("POST", PATH) in EXPECTED_ROUTES
    assert "POST" in STATE_CHANGING_METHODS


# --- 조립 (실제 service와 가짜 포트) ------------------------------------------------


def test_reaction_is_assembled_from_the_two_folders_stores(
    real_client: TestClient, fakes: NormalReactionFakes
) -> None:
    """rb1의 liked는 204이고, 대상 찾기, 반응 더하기, 좋아요 넣기의 순서로 불린다.

    대상 찾기가 받은 사용자는 쿠키의 사용자(READER_ID)이고, 좋아요 넣기가 받은 대상은 대상(rb1)이다.
    각 호출이 어느 의존성의 구현체로 갔는지는 아래 테스트가 본다.
    """
    response = post(real_client, body("liked", 1000))

    assert_no_content(response)
    assert fakes.calls == [
        ("find_reaction_target", RB1, READER_ID),
        ("add_event", RB1, "liked", 1000),
        ("add_like", READER_ID, fakes.target_of["rb1"]),
    ]


def test_each_store_is_injected_from_its_own_dependency(
    people: People, fakes: NormalReactionFakes
) -> None:
    """대상 찾기는 get_recommendation_repository의 것만, 반응과 상태는 get_playback_repository의
    것만 쓴다.

    두 의존성에 서로 다른 목록을 쓰는 가짜를 넣어, 호출이 어느 의존성의 구현체로 갔는지 본다. 두
    저장소를 바꿔 넣거나 한 저장소로 둘 다 하는 조립은 여기서 드러난다.
    """
    split = normal_reaction_fakes()
    targets_calls: list[tuple[object, ...]] = []
    store_calls: list[tuple[object, ...]] = []
    split.targets.calls = targets_calls
    split.store.calls = store_calls
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_recommendation_repository] = lambda: split.targets
    app.dependency_overrides[get_playback_repository] = lambda: split.store

    with TestClient(app) as client:
        response = post(client, body("disliked", 2000))

    assert_no_content(response)
    assert targets_calls == [("find_reaction_target", RB1, READER_ID)]
    assert store_calls == [
        ("add_event", RB1, "disliked", 2000),
        ("add_dislike", READER_ID, split.target_of["rb1"]),
    ]
    # 전제: 처음 fixture의 가짜는 쓰이지 않았다.
    assert fakes.calls == []


def test_record_of_another_user_is_not_found_through_the_assembly(
    real_client: TestClient, fakes: NormalReactionFakes
) -> None:
    """reader가 other의 ro1에 보내면 404이고, 대상 찾기만 불린다."""
    response = post(real_client, VALID_BODY, url=events_url(RO1))

    assert_error(response, 404, "NOT_FOUND")
    assert fakes.calls == [("find_reaction_target", RO1, READER_ID)]


# --- 구조 ------------------------------------------------------------------------


def test_router_does_not_name_any_streaming_service() -> None:
    """경로 파일에는 spotify라는 낱말이 없다(코드, 주석, 독스트링, 대소문자 무시, ADR-075)."""
    assert ROUTER_PATH.is_file()
    assert "spotify" not in ROUTER_PATH.read_text(encoding="utf-8").lower()


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(f"{package}.")


def test_router_imports_only_the_allowed_app_modules() -> None:
    """경로 파일이 import하는 app/의 모듈은 공통 층, 두 폴더의 저장소, 같은 폴더의 둘뿐이다."""
    imported = imported_modules(ROUTER_PATH)
    app_modules = {name for name in imported if is_within(name, "app")}

    # 전제: 실제로 두 폴더의 저장소를 가져온다.
    assert {"app.recommendation.repository", "app.playback.repository"} <= app_modules
    outside = sorted(
        name
        for name in app_modules
        if not any(is_within(name, allowed) for allowed in ALLOWED_APP_MODULES)
    )
    assert outside == []
    for forbidden in ("app.adapters", "app.spotify", "app.recommendation.service", "sqlalchemy"):
        assert not [name for name in imported if is_within(name, forbidden)], forbidden
