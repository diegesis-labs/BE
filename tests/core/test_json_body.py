"""JSON 본문을 관문 뒤에 읽는 의존성의 테스트 (T6.2.3, ADR-076).

경로 함수가 Pydantic 모델을 본문 매개변수로 받으면 FastAPI는 관문을 풀기 전에 본문을 JSON으로
해석한다. 그래서 로그인하지 않은 요청이 깨진 JSON을 보내면 401이 아니라 400이 나간다.
app/core/json_body.py의 json_body는 본문을 의존성으로 읽어, 라우터의 dependencies로 건 관문을 지난
뒤에 검증하게 한다. 그 응답은 FastAPI의 형식 검사가 내는 400과 같은 모양이어야 한다(API.md 2.3절).

관문 구실을 하는 의존성은 정해 둔 헤더가 없는 요청에 401을 올린다. 이 의존성은 헤더를 Header
매개변수가 아니라 Request로 읽는다. Header 매개변수가 있으면 FastAPI가 문서에 422를 싣고, 그것이
400으로 바뀌어, json_body_openapi가 400을 빠뜨려도 경로 매개변수가 없는 경로의 문서에서 드러나지
않기 때문이다.

테스트용 경로는 이 파일 안에서만 앱에 붙인다. app/ 아래에 두면 실제 서버에도 열린다. 상태를 바꾸는
요청에는 Origin을 붙인다(API.md 2.4절).
"""

import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, create_model

from app.core.errors import AppError, register_error_handlers
from app.core.json_body import document_json_bodies, json_body, json_body_openapi
from app.core.schemas import BodyInt
from app.main import create_app
from tests.support.imports import imported_modules
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.usefixtures("app_env")

REPO_ROOT = Path(__file__).resolve().parents[2]
JSON_BODY_PATH = REPO_ROOT / "app" / "core" / "json_body.py"

SAME_ORIGIN = {"Origin": TEST_FRONTEND_URL}
JSON = {"content-type": "application/json"}

# 관문을 통과하는 요청이 붙이는 헤더.
GATE_HEADER = "x-test-gate"
GATE_PASS = {GATE_HEADER: "pass"}

PREFIX = "/api/_test/json-body"
WITH_PATH_ROUTE = PREFIX + "/{item_id}"
WITHOUT_PATH_ROUTE = PREFIX
COMPARE_ROUTE = "/api/_test/json-body-compare"

# (메서드, 문서의 경로, 요청할 주소). 경로 매개변수가 있는 경로와 없는 경로.
ROUTES = [
    pytest.param(("PUT", WITH_PATH_ROUTE, PREFIX + "/item-1"), id="with-path-parameter"),
    pytest.param(("POST", WITHOUT_PATH_ROUTE, PREFIX), id="without-path-parameter"),
]


class TwoNumbers(BaseModel):
    """정수 필드 둘을 가진 시험용 요청 형식."""

    a: BodyInt
    b: BodyInt


@dataclass
class Record:
    """관문과 경로 함수가 불린 것."""

    gate: int = 0
    route: list[TwoNumbers] = field(default_factory=lambda: [])


def build_app(record: Record) -> FastAPI:
    """create_app()에 관문을 건 라우터와, 그 아래에 json_body로 본문을 받는 경로 둘을 붙인다."""
    app = create_app()

    async def gate(request: Request) -> None:
        record.gate += 1
        if request.headers.get(GATE_HEADER) != "pass":
            raise AppError(401, "NOT_AUTHENTICATED", "로그인이 필요합니다.")

    router = APIRouter(dependencies=[Depends(gate)])

    @router.put(WITH_PATH_ROUTE, openapi_extra=json_body_openapi(TwoNumbers))
    async def with_path(
        item_id: str, body: Annotated[TwoNumbers, Depends(json_body(TwoNumbers))]
    ) -> dict[str, Any]:
        record.route.append(body)
        return {"item_id": item_id, "type": type(body).__name__, "a": body.a, "b": body.b}

    @router.post(WITHOUT_PATH_ROUTE, openapi_extra=json_body_openapi(TwoNumbers))
    async def without_path(
        body: Annotated[TwoNumbers, Depends(json_body(TwoNumbers))],
    ) -> dict[str, Any]:
        record.route.append(body)
        return {"type": type(body).__name__, "a": body.a, "b": body.b}

    app.include_router(router)
    return app


def build_compare_app() -> FastAPI:
    """같은 형식을 FastAPI의 본문 매개변수로 받는, 관문 없는 견줄 경로를 붙인 앱.

    견줄 경로는 FastAPI가 그 형식의 스키마를 components에 싣는다. 그래서 json_body의 문서를 보는
    앱(build_app)과 따로 둔다. 한 앱에 함께 있으면 document_json_bodies가 스키마를 싣지 않아도
    components에 그 이름이 있게 된다.
    """
    app = create_app()

    @app.post(COMPARE_ROUTE)
    async def compare(body: TwoNumbers) -> dict[str, int]:
        return {"a": body.a, "b": body.b}

    return app


@pytest.fixture
def record() -> Record:
    return Record()


@pytest.fixture
def client(record: Record) -> Iterator[TestClient]:
    with TestClient(build_app(record), headers=SAME_ORIGIN) as test_client:
        yield test_client


def send(
    client: TestClient,
    route: tuple[str, str, str],
    content: bytes,
    headers: dict[str, str] | None = None,
) -> Any:
    method, _, url = route
    return client.request(method, url, content=content, headers=headers)


def assert_validation_error(response: Any, fields: list[str]) -> None:
    """형식 검사의 400과 같은 모양이고, detail의 field가 차례로 fields다."""
    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "요청 형식이 올바르지 않습니다."
    assert isinstance(body["detail"], list)
    assert [item["field"] for item in body["detail"]] == fields
    for item in body["detail"]:
        assert set(item) == {"field", "reason"}
        assert isinstance(item["reason"], str) and item["reason"]


# --- 관문이 먼저다 --------------------------------------------------------------------

# 관문을 통과하지 못하는 요청이 보내는 본문. 깨진 JSON을 빼지 않는다. 타입만 틀린 본문은 본문을
# 매개변수로 받는 틀린 구현에서도 401이므로, 그것만으로는 관문이 먼저인지 알 수 없다.
BODIES_BEFORE_GATE = [
    pytest.param(b"{not json", id="broken-json"),
    pytest.param(b"", id="empty-body"),
    pytest.param(b"\xff", id="not-utf-8"),
    pytest.param(b'{"a": "1", "b": 0}', id="wrong-type-only"),
    pytest.param(b"{}", id="empty-object"),
]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("content", BODIES_BEFORE_GATE)
def test_gate_answers_before_the_body_is_read(
    client: TestClient, record: Record, route: tuple[str, str, str], content: bytes
) -> None:
    response = send(client, route, content, JSON)

    assert response.status_code == 401, response.text
    assert response.json()["code"] == "NOT_AUTHENTICATED"
    assert record.gate == 1
    assert record.route == []


# --- 관문을 통과한 뒤의 JSON이 아닌 본문 ----------------------------------------------

NOT_JSON_BODIES = [
    pytest.param(b"{not json", id="broken-json"),
    pytest.param(b"", id="empty-body"),
    pytest.param(b"\xff", id="not-utf-8"),
    pytest.param(b"[" * 100_000, id="deeply-nested-unclosed"),
]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("content", NOT_JSON_BODIES)
def test_body_that_is_not_json_is_a_validation_error_without_a_field(
    client: TestClient, record: Record, route: tuple[str, str, str], content: bytes
) -> None:
    response = send(client, route, content, {**JSON, **GATE_PASS})

    assert_validation_error(response, [""])
    assert record.route == []


def test_body_the_parser_cannot_handle_is_a_validation_error_not_a_server_error(
    client: TestClient, record: Record
) -> None:
    # 해석기가 감당하지 못하는 본문(너무 깊은 중첩, int(str)이 읽지 못하는 긴 정수)도 500이 아니다.
    route = ("POST", WITHOUT_PATH_ROUTE, PREFIX)
    for content in (b"[" * 1_000_000 + b"]" * 1_000_000, b'{"a": ' + b"1" * 5000 + b', "b": 0}'):
        response = send(client, route, content, {**JSON, **GATE_PASS})

        assert_validation_error(response, [""])
    assert record.route == []


# --- 형식에 맞지 않는 본문 ------------------------------------------------------------


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("content", "fields"),
    [
        pytest.param(b"{}", ["a", "b"], id="empty-object-names-both-fields-in-order"),
        pytest.param(b'{"a": 1}', ["b"], id="missing-field"),
        pytest.param(b'{"a": "1", "b": 0}', ["a"], id="wrong-type"),
        pytest.param(b'{"a": 1, "b": true}', ["b"], id="boolean-is-not-an-integer"),
        pytest.param(b"[]", [""], id="list"),
        pytest.param(b"null", [""], id="null"),
        pytest.param(b'"1"', [""], id="string"),
    ],
)
def test_body_that_does_not_fit_the_model_names_its_fields(
    client: TestClient,
    record: Record,
    route: tuple[str, str, str],
    content: bytes,
    fields: list[str],
) -> None:
    response = send(client, route, content, {**JSON, **GATE_PASS})

    assert response.status_code != 422
    assert_validation_error(response, fields)
    assert record.route == []


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"{}", id="empty-object"),
        pytest.param(b'{"a": "1", "b": 0}', id="wrong-type"),
    ],
)
def test_validation_error_is_the_same_as_for_a_body_parameter(
    client: TestClient, content: bytes
) -> None:
    with TestClient(build_compare_app(), headers=SAME_ORIGIN) as compare_client:
        expected = compare_client.post(COMPARE_ROUTE, content=content, headers=JSON)

    response = client.post(PREFIX, content=content, headers={**JSON, **GATE_PASS})

    assert expected.status_code == 400
    assert response.status_code == expected.status_code
    assert response.json() == expected.json()


# --- 맞는 본문 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content_type",
    [
        pytest.param("application/json", id="json"),
        pytest.param(None, id="no-content-type"),
        pytest.param("text/plain", id="text-plain"),
    ],
)
def test_route_receives_an_instance_of_the_model(
    client: TestClient, record: Record, content_type: str | None
) -> None:
    headers = dict(GATE_PASS)
    if content_type is not None:
        headers["content-type"] = content_type

    response = client.put(PREFIX + "/item-1", content=b'{"a": 3, "b": -4}', headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {"item_id": "item-1", "type": "TwoNumbers", "a": 3, "b": -4}
    assert record.route == [TwoNumbers(a=3, b=-4)]
    assert type(record.route[0]) is TwoNumbers


def test_route_without_path_parameter_receives_the_body(client: TestClient, record: Record) -> None:
    response = client.post(PREFIX, content=b'{"a": 0, "b": 1}', headers={**JSON, **GATE_PASS})

    assert response.status_code == 200, response.text
    assert response.json() == {"type": "TwoNumbers", "a": 0, "b": 1}
    assert record.route == [TwoNumbers(a=0, b=1)]


# --- 문서 -----------------------------------------------------------------------------


def test_json_body_openapi_gives_exactly_the_request_body_and_the_400() -> None:
    assert json_body_openapi(TwoNumbers) == {
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/TwoNumbers"}}
            },
        },
        "responses": {
            "400": {
                "description": "- `VALIDATION_ERROR`: 요청의 형식이나 값이 잘못됐을 때",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ValidationErrorResponse"}
                    }
                },
            }
        },
    }


def assert_documents_the_json_body(document: dict[str, Any], method: str, path: str) -> None:
    operation = document["paths"][path][method.lower()]
    request_body = operation["requestBody"]
    assert request_body["required"] is True
    assert request_body["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/TwoNumbers"}}
    }
    schemas = document["components"]["schemas"]
    assert schemas["TwoNumbers"] == TwoNumbers.model_json_schema()
    responses = operation["responses"]
    assert "422" not in responses
    assert responses["400"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ValidationErrorResponse"
    }
    assert "ValidationErrorResponse" in schemas


@pytest.mark.parametrize("route", ROUTES)
def test_openapi_documents_the_request_body_and_its_400(
    client: TestClient, route: tuple[str, str, str]
) -> None:
    method, path, _ = route

    first = client.get("/api/openapi.json").json()
    second = client.get("/api/openapi.json").json()

    assert_documents_the_json_body(first, method, path)
    assert second == first


def test_openapi_schema_of_the_model_is_written_as_an_integer_pair() -> None:
    # 전제: 위의 단언이 견주는 스키마가 형식의 필드를 실제로 담는다.
    schema = TwoNumbers.model_json_schema()

    assert schema["required"] == ["a", "b"]
    assert {name: value["type"] for name, value in schema["properties"].items()} == {
        "a": "integer",
        "b": "integer",
    }


def test_same_schema_name_with_other_fields_is_an_error() -> None:
    response_model = create_model("Clash", x=(int, ...))
    body_model = create_model("Clash", y=(str, ...))
    app = FastAPI()
    register_error_handlers(app)
    document_json_bodies(app)

    @app.get("/test/clash", response_model=response_model)
    def read_clash() -> Any:
        return {"x": 1}

    @app.post("/test/clash", openapi_extra=json_body_openapi(body_model))
    def write_clash(body: Annotated[Any, Depends(json_body(body_model))]) -> None:
        return None

    with pytest.raises(RuntimeError):
        app.openapi()


class Inner(BaseModel):
    x: int


class Outer(BaseModel):
    inner: Inner


def test_model_with_a_nested_model_is_refused() -> None:
    with pytest.raises(ValueError):
        json_body(Outer)
    with pytest.raises(ValueError):
        json_body_openapi(Outer)


# --- 실제 앱에 걸려 있다 --------------------------------------------------------------


def test_create_app_documents_json_bodies_by_itself() -> None:
    # 테스트가 document_json_bodies를 따로 부르지 않는다. create_app()이 부른다.
    app = create_app()

    @app.post("/api/_test/json-body-real", openapi_extra=json_body_openapi(TwoNumbers))
    async def real(body: Annotated[TwoNumbers, Depends(json_body(TwoNumbers))]) -> None:
        return None

    with TestClient(app) as client:
        document = client.get("/api/openapi.json").json()

    assert_documents_the_json_body(document, "POST", "/api/_test/json-body-real")


class Shelf(BaseModel):
    name: str


def build_plain_app() -> FastAPI:
    """json_body를 쓰지 않는 경로만 있는 새 앱."""
    app = FastAPI()

    @app.post("/test/shelves/{shelf_id}")
    def put_shelf(shelf_id: str, shelf: Shelf) -> Shelf:
        return shelf

    @app.get("/test/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def test_document_without_json_bodies_is_not_changed() -> None:
    plain = build_plain_app()
    documented = build_plain_app()
    document_json_bodies(documented)

    assert documented.openapi() == plain.openapi()


# --- 의존 ---------------------------------------------------------------------------


def test_json_body_imports_only_errors_from_app() -> None:
    imported = imported_modules(JSON_BODY_PATH)

    from_app = {name for name in imported if name == "app" or name.startswith("app.")}
    assert "app.core.errors" in from_app
    assert {
        name
        for name in from_app
        if name != "app.core.errors" and not name.startswith("app.core.errors.")
    } == set()


def test_json_body_imports_only_the_standard_library_fastapi_and_pydantic() -> None:
    top_modules = {name.split(".")[0] for name in imported_modules(JSON_BODY_PATH)}

    assert top_modules - sys.stdlib_module_names - {"fastapi", "pydantic", "app"} == set()
