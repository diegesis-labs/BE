"""공통 에러 형식의 테스트 (TC-0.3.1 ~ TC-0.3.5).

모든 테스트는 `create_app()`으로 만든 앱을 쓴다. 처리기를 따로 만든 앱에만 등록해서 확인하면,
`create_app()`이 처리기를 등록하지 않아도 초록이 되기 때문이다. 다만 OpenAPI 문서에 공통 형식의
400이 하나도 없는 경우를 보는 테스트 하나는 `register_error_handlers()`만 건 앱을 쓴다.
`create_app()`의 문서에는 그 400이 이미 있어 그 경우를 만들 수 없다.
검증 실패, 처리되지 않은 예외, AppError를 일으킬 경로는 이 파일 안에서만 그 앱에 붙인다.
테스트용 경로가 `app/` 아래에 있으면 실제 서버에도 열린다.
"""

import json
import logging
import re
from collections.abc import Iterator
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI, HTTPException, Path
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import (
    BAD_GATEWAY,
    NOT_FOUND,
    AppError,
    DetailItems,
    ErrorKind,
    FieldProblem,
    document_app_errors,
    raises,
    range_validation_error,
    register_error_handlers,
    validation_error_openapi_response,
)
from app.core.schemas import PathInt
from app.main import create_app
from tests.support.openapi import documented_errors, resolve, response_schema
from tests.support.settings import TEST_FRONTEND_URL

# 처리되지 않은 예외의 메시지에 넣는 비밀값. 응답 어디에도 나오면 안 된다.
SECRET_DSN = "postgresql://user:secret-pw@db/x"
SECRET_FRAGMENT = "secret-pw"
UNHANDLED_MESSAGE = f"데이터베이스에 연결하지 못했습니다: {SECRET_DSN}"

# HTTP 예외에 넣는 원문. 응답의 message는 이 원문이 아니라 처리기가 정한 한국어 문장이어야 한다.
RAW_HTTP_DETAIL = "raw detail from the raising code"

HANGUL = re.compile(r"[가-힣]")


class Item(BaseModel):
    price: int


class Order(BaseModel):
    item: Item
    extras: list[Item] = []


def build_app() -> FastAPI:
    """create_app()으로 만든 앱에 테스트용 경로를 붙인다."""
    app = create_app()

    @app.get("/test/items")
    def list_items(limit: int) -> dict[str, int]:
        return {"limit": limit}

    @app.post("/test/orders")
    def create_order(order: Order) -> dict[str, int]:
        return {"price": order.item.price}

    @app.get("/test/unhandled")
    def raise_unhandled() -> dict[str, str]:
        raise RuntimeError(UNHANDLED_MESSAGE)

    @app.get("/test/app-error/with-detail")
    def raise_app_error_with_detail() -> dict[str, str]:
        raise AppError(
            409,
            "BOOK_VERSION_CONFLICT",
            "이미 같은 버전의 책이 있습니다.",
            detail={"book_id": "book-1", "versions": [1, 2]},
        )

    @app.get("/test/app-error/without-detail")
    def raise_app_error_without_detail() -> dict[str, str]:
        raise AppError(409, "BOOK_VERSION_CONFLICT", "이미 같은 버전의 책이 있습니다.")

    @app.get("/test/fastapi-http/{status_code}")
    def raise_fastapi_http(status_code: int, etag: str | None = None) -> dict[str, str]:
        headers = {"ETag": etag} if etag else None
        raise HTTPException(status_code=status_code, detail=RAW_HTTP_DETAIL, headers=headers)

    @app.get("/test/starlette-http/{status_code}")
    def raise_starlette_http(status_code: int, etag: str | None = None) -> dict[str, str]:
        headers = {"ETag": etag} if etag else None
        raise StarletteHTTPException(
            status_code=status_code, detail=RAW_HTTP_DETAIL, headers=headers
        )

    return app


# 상태를 바꾸는 요청은 프론트엔드와 같은 Origin을 붙여 보낸다(docs/API.md 2.4절). 그런 요청을
# 보내는 테스트는 출처 확인이 설정을 읽으므로 `app_env`를 쓴다.
SAME_ORIGIN = {"Origin": TEST_FRONTEND_URL}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app(), headers=SAME_ORIGIN) as test_client:
        yield test_client


@pytest.fixture
def server_error_client() -> Iterator[TestClient]:
    """처리되지 않은 예외를 테스트로 다시 던지지 않고, 서버가 보낸 응답을 그대로 돌려준다."""
    with TestClient(build_app(), raise_server_exceptions=False, headers=SAME_ORIGIN) as test_client:
        yield test_client


def assert_korean_sentence(message: object) -> None:
    assert isinstance(message, str)
    assert HANGUL.search(message), f"message가 한국어 문장이 아니다: {message!r}"


# --- TC-0.3.1 ---------------------------------------------------------------


def test_unknown_path_returns_not_found_with_code_and_message_only(client: TestClient) -> None:
    response = client.get("/api/this-path-does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == "NOT_FOUND"
    assert_korean_sentence(body["message"])


# --- TC-0.3.2 ---------------------------------------------------------------


def test_invalid_query_value_returns_validation_error(client: TestClient) -> None:
    response = client.get("/test/items", params={"limit": "not-a-number"})

    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "요청 형식이 올바르지 않습니다."
    assert [item["field"] for item in body["detail"]] == ["limit"]
    for item in body["detail"]:
        assert set(item) == {"field", "reason"}
        assert isinstance(item["reason"], str) and item["reason"]


@pytest.mark.usefixtures("app_env")
def test_invalid_nested_body_field_is_named_by_dotted_path_without_location(
    client: TestClient,
) -> None:
    response = client.post(
        "/test/orders",
        json={"item": {"price": "not-a-number"}, "extras": [{"price": "also-not-a-number"}]},
    )

    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "요청 형식이 올바르지 않습니다."
    # body나 query 같은 위치는 이름에 넣지 않는다. 목록의 순번도 경로의 한 마디로 잇는다.
    assert sorted(item["field"] for item in body["detail"]) == ["extras.0.price", "item.price"]
    for item in body["detail"]:
        assert set(item) == {"field", "reason"}
        assert isinstance(item["reason"], str) and item["reason"]


@pytest.mark.usefixtures("app_env")
@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b'{"item": {"price": 1},', id="unparsable-json"),
        pytest.param(b"[1, 2]", id="body-is-not-an-object"),
    ],
)
def test_body_error_without_a_field_has_empty_field(client: TestClient, content: bytes) -> None:
    # 특정 필드를 가리킬 수 없는 오류의 field는 빈 문자열이다(API.md 2.3절). 깨진 JSON의 오류
    # 위치에는 글자 번호가 들어 있어서, 그것을 이름으로 이으면 "12" 같은 없는 필드가 나간다.
    response = client.post(
        "/test/orders", content=content, headers={"content-type": "application/json"}
    )

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert [item["field"] for item in body["detail"]] == [""]
    for item in body["detail"]:
        assert set(item) == {"field", "reason"}
        assert isinstance(item["reason"], str) and item["reason"]


# --- TC-0.3.3 ---------------------------------------------------------------


def test_unhandled_exception_returns_internal_error_without_leaking(
    server_error_client: TestClient,
) -> None:
    response = server_error_client.get("/test/unhandled")

    assert response.status_code == 500
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == "INTERNAL_ERROR"
    assert_korean_sentence(body["message"])
    # 응답의 어디에도 예외의 메시지, 타입, 스택이 없어야 한다.
    assert SECRET_FRAGMENT not in response.text
    assert "데이터베이스에 연결하지 못했습니다" not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text


def test_unhandled_exception_is_logged_with_its_stack(
    server_error_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        server_error_client.get("/test/unhandled")

    logged = [
        record
        for record in caplog.records
        if record.levelno >= logging.ERROR
        and record.exc_info is not None
        and isinstance(record.exc_info[1], RuntimeError)
        and str(record.exc_info[1]) == UNHANDLED_MESSAGE
    ]
    assert logged, "처리되지 않은 예외가 스택과 함께 서버 로그에 남지 않았다"
    assert logged[0].exc_info is not None
    assert logged[0].exc_info[2] is not None


# --- TC-0.3.4 ---------------------------------------------------------------


@pytest.mark.usefixtures("app_env")
def test_wrong_method_returns_method_not_allowed(client: TestClient) -> None:
    response = client.post("/test/items")

    assert response.status_code == 405
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == "METHOD_NOT_ALLOWED"
    assert_korean_sentence(body["message"])
    # 응답 형식을 바꾸더라도 어떤 메서드를 쓸 수 있는지 알리는 헤더는 그대로 둔다.
    assert response.headers["allow"] == "GET"


# --- TC-0.3.5 ---------------------------------------------------------------


def test_app_error_is_returned_as_given(client: TestClient) -> None:
    response = client.get("/test/app-error/with-detail")

    assert response.status_code == 409
    assert response.json() == {
        "code": "BOOK_VERSION_CONFLICT",
        "message": "이미 같은 버전의 책이 있습니다.",
        "detail": {"book_id": "book-1", "versions": [1, 2]},
    }


def test_app_error_without_detail_omits_the_detail_key(client: TestClient) -> None:
    response = client.get("/test/app-error/without-detail")

    assert response.status_code == 409
    body = response.json()
    assert "detail" not in body
    assert body == {"code": "BOOK_VERSION_CONFLICT", "message": "이미 같은 버전의 책이 있습니다."}


# --- 그 밖의 HTTP 예외 (docs/API.md 2.3절의 표와, 표에 없는 상태의 code) ---------


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
@pytest.mark.parametrize(
    ("status_code", "code"),
    [
        # 표에 있는 상태는 표의 code를 쓴다. FastAPI는 본문을 해석하지 못하면 스스로 400을 던진다.
        (400, "VALIDATION_ERROR"),
        (401, "NOT_AUTHENTICATED"),
        (404, "NOT_FOUND"),
        (405, "METHOD_NOT_ALLOWED"),
        (500, "INTERNAL_ERROR"),
        # 표에 없는 상태는 HTTP 상태의 영문 이름을 쓴다.
        (409, "CONFLICT"),
        (429, "TOO_MANY_REQUESTS"),
    ],
)
def test_http_exception_is_converted_to_error_format(
    client: TestClient, source: str, status_code: int, code: str
) -> None:
    response = client.get(f"/test/{source}/{status_code}")

    assert response.status_code == status_code
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == code
    assert_korean_sentence(body["message"])
    assert RAW_HTTP_DETAIL not in response.text


def test_http_401_takes_code_and_message_from_the_gate_error_kind(client: TestClient) -> None:
    """HTTP 예외 401과 관문의 401은 같은 ErrorKind 하나에서 code와 message를 얻는다(4차 리뷰 ARC-1).

    ADR-052는 오류 한 가지의 상태 코드, code, message를 한곳에 둔다. 두 곳에 따로 적으면 한쪽만
    고쳐 같은 401의 message가 갈라질 수 있다. 500(INTERNAL_ERROR)과 같이 errors.py에 둔다.
    """
    from app.core import errors, gate

    assert getattr(errors, "NOT_AUTHENTICATED", None) is gate.NOT_AUTHENTICATED
    response = client.get("/test/starlette-http/401")
    assert response.json() == {
        "code": gate.NOT_AUTHENTICATED.code,
        "message": gate.NOT_AUTHENTICATED.message,
    }


def error_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """에러 처리기의 로거가 남긴 ERROR 이상의 기록."""
    return [
        record
        for record in caplog.records
        if record.name == "app.core.errors" and record.levelno >= logging.ERROR
    ]


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
def test_http_exception_with_unnamed_status_is_an_internal_error(
    client: TestClient, caplog: pytest.LogCaptureFixture, source: str
) -> None:
    # 499처럼 HTTP 표준에 이름이 없는 상태는 처리기가 code를 정할 수 없다. 던진 코드의 잘못이므로
    # 예상하지 못한 문제(500, INTERNAL_ERROR)로 응답한다. 처리기 자신이 예외를 내면 안 된다.
    # client는 서버의 예외를 테스트로 다시 던지므로, 처리기가 터지면 여기서 실패한다.
    with caplog.at_level(logging.ERROR, logger="app.core.errors"):
        response = client.get(f"/test/{source}/499")

    assert response.status_code == 500
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "서버에서 예상하지 못한 문제가 생겼습니다.",
    }
    # 응답은 500이지만 던진 상태는 499다. 무엇을 던졌는지는 서버 로그에만 남는다.
    records = error_records(caplog)
    assert len(records) == 1, records
    assert "499" in records[0].getMessage()
    assert f"/test/{source}/499" in records[0].getMessage()


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
@pytest.mark.parametrize("status_code", [500, 503, 499])
def test_http_exception_answered_as_server_error_is_logged_with_its_stack(
    client: TestClient, caplog: pytest.LogCaptureFixture, source: str, status_code: int
) -> None:
    # 코드가 직접 던진 5xx와 이름 없는 상태(499 → 500)는 응답만으로는 처리되지 않은 예외와 구별되지
    # 않는다. 원인을 찾을 수 있게 무엇을 어디서 던졌는지를 서버 로그에 스택과 함께 남긴다.
    with caplog.at_level(logging.ERROR, logger="app.core.errors"):
        response = client.get(f"/test/{source}/{status_code}")

    assert response.status_code >= 500
    records = error_records(caplog)
    assert len(records) == 1, records
    message = records[0].getMessage()
    assert "GET" in message and f"/test/{source}/{status_code}" in message, message
    assert str(status_code) in message, message
    assert RAW_HTTP_DETAIL in message, message
    exc_info = records[0].exc_info
    assert exc_info is not None, "스택이 남지 않았다"
    assert isinstance(exc_info[1], StarletteHTTPException)
    assert exc_info[1].status_code == status_code
    assert exc_info[2] is not None


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
@pytest.mark.parametrize("status_code", [400, 404, 409])
def test_http_exception_answered_as_client_error_is_not_logged_as_error(
    client: TestClient, caplog: pytest.LogCaptureFixture, source: str, status_code: int
) -> None:
    # 4xx는 요청한 쪽의 문제다. 서버 오류 로그에 섞이면 원인을 찾아야 할 기록이 묻힌다.
    with caplog.at_level(logging.ERROR, logger="app.core.errors"):
        response = client.get(f"/test/{source}/{status_code}")

    assert response.status_code == status_code
    assert error_records(caplog) == []


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
@pytest.mark.parametrize("status_code", [204, 205, 304])
def test_http_exception_without_body_status_has_no_body(
    client: TestClient, source: str, status_code: int
) -> None:
    # 이 상태들의 응답에는 본문이 있으면 안 된다(RFC 9110). 본문을 붙이면 서버가 응답을 끊는다.
    response = client.get(f"/test/{source}/{status_code}")

    assert response.status_code == status_code
    assert response.content == b""


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
def test_http_exception_without_body_keeps_its_headers(client: TestClient, source: str) -> None:
    # 본문을 빼더라도 예외가 함께 실은 헤더(304의 ETag 등)는 그대로 보낸다.
    response = client.get(f"/test/{source}/304", params={"etag": '"v1"'})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == '"v1"'


# --- OpenAPI 문서의 검증 실패 응답 (docs/API.md 1절, 2.3절) -------------------------


def schema_of(document: dict[str, Any], response: dict[str, Any]) -> dict[str, Any]:
    ref = response["content"]["application/json"]["schema"]["$ref"]
    assert ref.startswith("#/components/schemas/"), ref
    return document["components"]["schemas"][ref.removeprefix("#/components/schemas/")]


def test_openapi_documents_validation_failure_as_400_in_error_format(client: TestClient) -> None:
    # 프론트엔드는 이 문서에서 타입을 만든다. 실제 응답(400, {code, message, detail})과 같아야 한다.
    document = client.get("/api/openapi.json").json()

    # FastAPI의 기본 422(HTTPValidationError)는 어느 경로에도 없다. 이 서버의 422는 BUNDLE_INVALID
    # 하나뿐이며, 그것은 그 오류를 내는 경로가 raises로 적어 싣는다(ADR-052).
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            unprocessable = operation["responses"].get("422")
            if unprocessable is None:
                continue
            code = schema_of(document, unprocessable).get("properties", {}).get("code", {})
            assert code.get("const") == "BUNDLE_INVALID", f"{method.upper()} {path}의 422: {code}"
    schemas = document["components"]["schemas"]
    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas

    actual = client.get("/test/items", params={"limit": "not-a-number"}).json()
    for path, method in (("/test/items", "get"), ("/test/orders", "post")):
        error = schema_of(document, document["paths"][path][method]["responses"]["400"])
        assert set(error["properties"]) == set(actual) == {"code", "message", "detail"}
        # detail은 추가 정보가 있을 때에만 들어간다(docs/API.md 2.3절). 같은 400이라도
        # 본문을 해석하지 못한 HTTP 예외에는 detail이 없다
        # (test_body_parse_failure_matches_documented_400).
        assert set(error["required"]) == {"code", "message"}
        assert error["properties"]["code"]["type"] == "string"
        assert error["properties"]["code"]["const"] == actual["code"] == "VALIDATION_ERROR"
        assert error["properties"]["message"]["type"] == "string"
        items = error["properties"]["detail"]
        assert items["type"] == "array"
        item_ref = items["items"]["$ref"].removeprefix("#/components/schemas/")
        item = schemas[item_ref]
        assert set(item["properties"]) == set(actual["detail"][0]) == {"field", "reason"}
        assert set(item["required"]) == {"field", "reason"}
        assert item["properties"]["field"]["type"] == "string"
        assert item["properties"]["reason"]["type"] == "string"
        assert all(isinstance(actual["detail"][0][key], str) for key in ("field", "reason"))


@pytest.mark.usefixtures("app_env")
def test_body_parse_failure_matches_documented_400(client: TestClient) -> None:
    # UTF-8이 아닌 본문은 FastAPI가 해석하지 못해 스스로 HTTP 예외 400을 던진다. 그 응답도
    # 같은 operation의 문서가 적은 400 스키마에 맞아야 한다. 프론트엔드는 그 문서에서 만든
    # 타입으로 응답을 읽는다.
    document = client.get("/api/openapi.json").json()
    response = client.post(
        "/test/orders",
        content=b'{"item": {"price": "\xff"}}',
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 400
    body = response.json()
    error = schema_of(document, document["paths"]["/test/orders"]["post"]["responses"]["400"])
    missing = set(error["required"]) - set(body)
    assert not missing, f"문서가 필수로 적은 키가 응답에 없다: {missing} (응답: {body})"
    assert set(body) <= set(error["properties"]), body
    assert body["code"] == error["properties"]["code"]["const"]
    assert isinstance(body["message"], str)


def test_openapi_does_not_add_400_to_operations_without_input(client: TestClient) -> None:
    document = client.get("/api/openapi.json").json()

    # 입력이 없으므로 400이 없다. 오류로는 모든 경로에 싣는 500만 있다(ADR-052).
    assert set(document["paths"]["/api/health"]["get"]["responses"]) == {"200", "500"}


class OtherError(BaseModel):
    reason: str


def test_openapi_drops_fastapi_validation_schemas_even_without_a_common_400() -> None:
    """422를 지웠으면 그것이 가리키던 FastAPI의 스키마도 지운다(2차 리뷰 ARC-1).

    경로가 400에 다른 모델을 직접 실었으면 공통 형식의 400은 그 경로에 들어가지 않는다. 그런
    경로뿐인 문서에서도 HTTPValidationError와 ValidationError는 아무도 가리키지 않게 되므로 남기지
    않는다. 프론트엔드가 이 문서로 만드는 타입에 이 서버가 쓰지 않는 형식이 섞이기 때문이다. 공통
    형식의 스키마는 가리키는 400이 없으므로 넣지 않는다.
    """
    app = FastAPI()
    register_error_handlers(app)

    @app.post("/test/orders", responses={400: {"model": OtherError}})
    def create_order(order: Order) -> dict[str, int]:
        return {"price": order.item.price}

    document = app.openapi()

    responses = document["paths"]["/test/orders"]["post"]["responses"]
    assert "422" not in responses
    assert schema_of(document, responses["400"]) == document["components"]["schemas"]["OtherError"]
    schemas = document["components"]["schemas"]
    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas
    assert "ValidationErrorResponse" not in schemas


# --- OpenAPI 문서에 싣는 오류 (ADR-052) ----------------------------------------------
# 경로의 오류는 경로 함수와 그 경로가 거치는 의존성에 raises로 적은 것, 그리고 앱 전체에 등록한
# 것이다. 아래 테스트는 register_error_handlers()만 건 앱으로 그 장치를 본다. create_app()의 경로가
# 실제로 무엇을 싣는지는 tests/test_main_openapi.py가 본다.

UNAUTHORIZED = ErrorKind(401, "TEST_UNAUTHORIZED", "로그인하세요.", when="로그인하지 않았을 때")
FORBIDDEN_BY_DEPENDENCY = ErrorKind(403, "TEST_DENIED", "막혔습니다.", when="의존성이 막을 때")
FORBIDDEN_BY_ROUTE = ErrorKind(
    403, "TEST_ROUTE_DENIED", "경로가 막았습니다.", when="경로가 막을 때"
)
CONFLICT = ErrorKind(
    409,
    "TEST_CONFLICT",
    "겹칩니다.",
    when="겹칠 때",
    detail_items=DetailItems(
        "TestConflictItem",
        {
            "title": "TestConflictItem",
            "type": "object",
            "properties": {"key": {"title": "Key", "type": "string"}},
            "required": ["key"],
        },
    ),
)


@raises(UNAUTHORIZED)
def first_gate() -> None:
    return None


@raises(FORBIDDEN_BY_DEPENDENCY)
def second_gate(_: None = Depends(first_gate)) -> None:
    return None


def documented_app() -> FastAPI:
    """의존성의 의존성과, 같은 의존성을 두 길로 거치는 경로를 붙인 앱."""
    app = FastAPI()
    register_error_handlers(app)

    @app.post("/test/guarded", dependencies=[Depends(second_gate), Depends(first_gate)])
    @raises(FORBIDDEN_BY_ROUTE, CONFLICT)
    def guarded() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/test/open")
    def open_route() -> dict[str, str]:
        return {"ok": "yes"}

    return app


def test_errors_raised_by_route_and_dependencies_are_documented_by_status() -> None:
    document = documented_app().openapi()

    assert documented_errors(document, "POST", "/test/guarded") == {
        401: {"TEST_UNAUTHORIZED"},
        403: {"TEST_DENIED", "TEST_ROUTE_DENIED"},
        409: {"TEST_CONFLICT"},
        500: {"INTERNAL_ERROR"},
    }
    assert documented_errors(document, "GET", "/test/open") == {500: {"INTERNAL_ERROR"}}
    responses = document["paths"]["/test/guarded"]["post"]["responses"]
    # 상태 코드 순서로 놓인다. 같은 의존성을 두 길로 거쳐도 한 번만 실린다.
    assert list(responses) == ["200", "401", "403", "409", "500"]
    forbidden = response_schema(document, responses["403"])
    assert len(forbidden["anyOf"]) == 2
    assert responses["403"]["description"].splitlines() == [
        "- `TEST_ROUTE_DENIED`: 경로가 막을 때",
        "- `TEST_DENIED`: 의존성이 막을 때",
    ]
    unauthorized = resolve(document, response_schema(document, responses["401"]))
    assert unauthorized == {
        "title": "TestUnauthorizedResponse",
        "type": "object",
        "properties": {
            "code": {"title": "Code", "type": "string", "const": "TEST_UNAUTHORIZED"},
            "message": {"title": "Message", "type": "string"},
        },
        "required": ["code", "message"],
    }


def test_error_with_detail_items_documents_detail_as_required() -> None:
    document = documented_app().openapi()

    responses = document["paths"]["/test/guarded"]["post"]["responses"]
    conflict = resolve(document, response_schema(document, responses["409"]))
    assert conflict["required"] == ["code", "message", "detail"]
    items = conflict["properties"]["detail"]["items"]
    assert CONFLICT.detail_items is not None
    assert resolve(document, items) == CONFLICT.detail_items.schema


def test_app_errors_are_documented_only_for_the_methods_they_apply_to() -> None:
    app = documented_app()
    document_app_errors(app, CONFLICT, applies_to=lambda method: method == "GET")

    document = app.openapi()

    assert 409 in documented_errors(document, "GET", "/test/open")
    assert documented_errors(document, "POST", "/test/guarded")[409] == {"TEST_CONFLICT"}


def test_documenting_again_gives_the_same_document() -> None:
    """FastAPI는 문서를 한 번 만들어 두고 같은 객체를 돌려준다. 다시 고쳐도 결과가 같아야 한다."""
    app = documented_app()
    with TestClient(app) as client:
        first = client.get("/openapi.json").json()
        second = client.get("/openapi.json").json()

    assert first == second


def test_documented_422_survives_the_second_pass_without_adding_a_400() -> None:
    """문서를 다시 고칠 때 앞 단계가 지우는 422는 FastAPI의 검증 실패뿐이다.

    raises로 실은 422까지 지우면, 입력이 없는 경로에 일어날 수 없는 400이 실린다.
    """
    app = FastAPI()
    register_error_handlers(app)
    unprocessable = ErrorKind(422, "TEST_INVALID", "어긋납니다.", when="어긋날 때")

    @app.post("/test/upload")
    @raises(unprocessable)
    def upload() -> dict[str, str]:
        return {"ok": "yes"}

    app.openapi()
    document = app.openapi()

    assert set(document["paths"]["/test/upload"]["post"]["responses"]) == {"200", "422", "500"}


def test_status_already_in_responses_with_other_content_is_an_error() -> None:
    """경로가 responses로 실은 응답과 겹치면 조용히 덮지 않고 실패한다."""
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/test/both", responses={403: {"description": "손으로 적은 403"}})
    @raises(FORBIDDEN_BY_ROUTE)
    def both() -> dict[str, str]:
        return {"ok": "yes"}

    with pytest.raises(RuntimeError, match="403"):
        app.openapi()


def test_same_code_defined_differently_is_an_error() -> None:
    app = FastAPI()
    register_error_handlers(app)
    other = ErrorKind(403, "TEST_DENIED", "다른 문장입니다.", when="다른 때")

    @app.get("/test/twice", dependencies=[Depends(second_gate)])
    @raises(other)
    def twice() -> dict[str, str]:
        return {"ok": "yes"}

    with pytest.raises(RuntimeError, match="TEST_DENIED"):
        app.openapi()


def test_error_schema_named_like_another_schema_is_an_error() -> None:
    """오류의 스키마가 components의 다른 스키마와 이름이 같으면 덮지 않고 실패한다(4차 리뷰 TST-7).

    code가 VALIDATION_ERROR인 오류를 raises로 실으면, 그 스키마의 이름이 검증 실패 400의
    ValidationErrorResponse와 같다. 덮으면 400의 detail이 문서에서 사라진다.
    """
    app = FastAPI()
    register_error_handlers(app)
    clashing = ErrorKind(409, "VALIDATION_ERROR", "겹칩니다.", when="겹칠 때")

    @app.post("/test/orders")
    def create_order(order: Order) -> dict[str, int]:
        return {"price": order.item.price}

    @app.get("/test/clash")
    @raises(clashing)
    def clash() -> dict[str, str]:
        return {"ok": "yes"}

    with pytest.raises(RuntimeError, match="ValidationErrorResponse"):
        app.openapi()


def conflict_item(name: str, key_type: str) -> DetailItems:
    return DetailItems(
        name,
        {
            "title": name,
            "type": "object",
            "properties": {"key": {"title": "Key", "type": key_type}},
            "required": ["key"],
        },
    )


@pytest.mark.parametrize(
    ("other_items", "clashing_schema"),
    [
        pytest.param(
            conflict_item("TestConflictItem", "integer"), "TestConflictItem", id="same-items-name"
        ),
        pytest.param(
            conflict_item("OtherConflictItem", "string"),
            "TestConflictResponse",
            id="other-items-name",
        ),
    ],
)
def test_same_code_with_other_detail_on_another_route_is_an_error(
    other_items: DetailItems, clashing_schema: str
) -> None:
    """다른 경로가 같은 code를 다른 detail로 정의하면 덮지 않고 실패한다(4차 처분이 새로 발견한 것).

    스키마의 이름은 code와 DetailItems의 이름에서 나오므로, 문서 전체에서 이름 하나에 스키마가
    하나다. 뒤의 것으로 덮으면 앞 경로의 문서가 그 경로가 실제로 내지 않는 detail을 가리킨다.
    """
    app = FastAPI()
    register_error_handlers(app)
    other = ErrorKind(409, "TEST_CONFLICT", "겹칩니다.", when="겹칠 때", detail_items=other_items)

    @app.get("/test/first")
    @raises(CONFLICT)
    def first() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/test/second")
    @raises(other)
    def second() -> dict[str, str]:
        return {"ok": "yes"}

    with pytest.raises(RuntimeError, match=clashing_schema):
        app.openapi()


def test_two_codes_sharing_detail_items_name_with_other_schemas_is_an_error() -> None:
    """code가 달라도 DetailItems의 이름이 같은데 모양이 다르면 실패한다. 한 경로 안에서도 같다."""
    app = FastAPI()
    register_error_handlers(app)
    other = ErrorKind(
        422,
        "TEST_OTHER",
        "다릅니다.",
        when="다를 때",
        detail_items=conflict_item("TestConflictItem", "integer"),
    )

    @app.get("/test/both")
    @raises(CONFLICT, other)
    def both() -> dict[str, str]:
        return {"ok": "yes"}

    with pytest.raises(RuntimeError, match="TestConflictItem"):
        app.openapi()


def test_same_error_kind_on_two_routes_is_documented_once() -> None:
    """같은 ErrorKind를 여러 경로에 적는 것은 겹침이 아니다. 관문이 그렇게 쓰인다."""
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/test/first")
    @raises(CONFLICT)
    def first() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/test/second")
    @raises(CONFLICT)
    def second() -> dict[str, str]:
        return {"ok": "yes"}

    document = app.openapi()

    assert documented_errors(document, "GET", "/test/first")[409] == {"TEST_CONFLICT"}
    assert documented_errors(document, "GET", "/test/second")[409] == {"TEST_CONFLICT"}
    assert CONFLICT.detail_items is not None
    assert document["components"]["schemas"]["TestConflictItem"] == CONFLICT.detail_items.schema


def test_error_kind_builds_the_error_and_response_from_the_same_values() -> None:
    error = CONFLICT.error(detail=[{"key": "a"}])

    assert (error.status_code, error.code, error.message) == (409, "TEST_CONFLICT", "겹칩니다.")
    assert error.detail == [{"key": "a"}]
    response = UNAUTHORIZED.response()
    assert response.status_code == 401
    assert response.body == '{"code":"TEST_UNAUTHORIZED","message":"로그인하세요."}'.encode()


# --- TC-4.1.1 --------------------------------------------------------------------
# 기능 코드가 내는 404와 없는 경로의 404는 프론트엔드가 같은 모양으로 받는다. 두 응답의 본문을 서로
# 견주므로, NOT_FOUND의 문구를 상태별 표와 따로 적어 달라지면 실패한다.

NOT_FOUND_ROUTE = "/api/_test/not-found"


def not_found_app() -> FastAPI:
    app = create_app()

    @app.get(NOT_FOUND_ROUTE)
    @raises(NOT_FOUND)
    def missing() -> dict[str, str]:
        raise NOT_FOUND.error()

    return app


def test_not_found_raised_by_code_answers_like_an_unknown_path() -> None:
    with TestClient(not_found_app()) as client:
        raised = client.get(NOT_FOUND_ROUTE)
        unknown = client.get("/api/_test/no-such-path")

    assert (raised.status_code, unknown.status_code) == (404, 404)
    assert set(raised.json()) == {"code", "message"}
    assert raised.json()["code"] == "NOT_FOUND"
    assert raised.json() == unknown.json()


def test_not_found_is_documented_on_the_route_that_raises_it() -> None:
    with TestClient(not_found_app()) as client:
        document = client.get("/api/openapi.json").json()

    assert documented_errors(document, "GET", NOT_FOUND_ROUTE) == {
        404: {"NOT_FOUND"},
        500: {"INTERNAL_ERROR"},
    }


# --- TC-4.1.4 --------------------------------------------------------------------
# 검증이 실패할 수 없는 경로, 곧 매개변수가 모두 제약 없는 문자열 경로 매개변수이고 요청 본문이 없는
# 경로의 문서에는 400을 싣지 않는다(ADR-057). 판단은 경로의 이름이 아니라 매개변수의 모양으로
# 하므로, 실제 앱에 없는 경로 이름으로 본다.

STRING_PATH_ONLY = "/api/_test/shelves/{shelf_id}"
NO_PARAMETER = "/api/_test/shelves"
STRING_AND_PATH_INT = "/api/_test/shelves/{shelf_id}/rows/{row_no}"
STRING_AND_QUERY = "/api/_test/shelves/{shelf_id}/search"
CONSTRAINED_STRING = "/api/_test/labels/{label}"
STRING_AND_BODY = "/api/_test/shelves/{shelf_id}/notes"


class Note(BaseModel):
    text: str


def shelves_app() -> FastAPI:
    """TC-4.1.4의 여섯 경로를 붙인 create_app()의 앱."""
    app = create_app()

    @app.get(STRING_PATH_ONLY)
    def string_path_only(shelf_id: str) -> dict[str, str]:
        return {"shelf_id": shelf_id}

    @app.get(NO_PARAMETER)
    def no_parameter() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get(STRING_AND_PATH_INT)
    def string_and_path_int(shelf_id: str, row_no: PathInt) -> dict[str, str]:
        return {"shelf_id": shelf_id}

    @app.get(STRING_AND_QUERY)
    def string_and_query(shelf_id: str, q: str) -> dict[str, str]:
        return {"shelf_id": shelf_id}

    @app.get(CONSTRAINED_STRING)
    def constrained_string(label: Annotated[str, Path(max_length=8)]) -> dict[str, str]:
        return {"label": label}

    @app.post(STRING_AND_BODY)
    def string_and_body(shelf_id: str, note: Note) -> dict[str, str]:
        return {"shelf_id": shelf_id}

    return app


@pytest.fixture
def shelves_document() -> dict[str, Any]:
    with TestClient(shelves_app()) as client:
        return client.get("/api/openapi.json").json()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("GET", STRING_PATH_ONLY, id="string-path-only"),
        pytest.param("GET", NO_PARAMETER, id="no-parameter"),
    ],
)
def test_route_whose_validation_cannot_fail_documents_neither_400_nor_422(
    shelves_document: dict[str, Any], method: str, path: str
) -> None:
    responses = shelves_document["paths"][path][method.lower()]["responses"]

    assert "400" not in responses
    assert "422" not in responses


@pytest.mark.usefixtures("app_env")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("GET", STRING_AND_PATH_INT, id="string-and-path-int"),
        pytest.param("GET", STRING_AND_QUERY, id="string-and-query"),
        pytest.param("GET", CONSTRAINED_STRING, id="constrained-string"),
        pytest.param("POST", STRING_AND_BODY, id="string-and-body"),
    ],
)
def test_route_whose_validation_can_fail_documents_validation_error_as_400(
    shelves_document: dict[str, Any], method: str, path: str
) -> None:
    responses = shelves_document["paths"][path][method.lower()]["responses"]

    assert documented_errors(shelves_document, method, path)[400] == {"VALIDATION_ERROR"}
    assert "422" not in responses


def test_document_with_routes_that_cannot_fail_has_no_fastapi_validation_schemas(
    shelves_document: dict[str, Any],
) -> None:
    schemas = shelves_document["components"]["schemas"]

    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas


@pytest.mark.usefixtures("app_env")
def test_route_that_documents_its_own_400_keeps_it() -> None:
    # 묶음 적재는 본문을 직접 읽고 검증하므로 400을 responses에 직접 싣는다. 그대로 있어야 한다.
    with TestClient(create_app()) as client:
        document = client.get("/api/openapi.json").json()

    assert documented_errors(document, "POST", "/api/admin/bundles")[400] == {"VALIDATION_ERROR"}


def test_route_that_cannot_fail_but_documents_its_own_400_keeps_it() -> None:
    """경로가 responses에 직접 실은 400은 매개변수의 모양과 상관없이 건드리지 않는다."""
    app = FastAPI()
    register_error_handlers(app)

    @app.post(
        "/test/uploads/{upload_id}",
        responses={400: validation_error_openapi_response()},
    )
    def upload(upload_id: str) -> dict[str, str]:
        return {"upload_id": upload_id}

    document = app.openapi()

    responses = document["paths"]["/test/uploads/{upload_id}"]["post"]["responses"]
    assert responses["400"] == validation_error_openapi_response()
    assert "422" not in responses
    assert "ValidationErrorResponse" in document["components"]["schemas"]


# --- 범위 위반의 400 (T6.2.3) ------------------------------------------------------------


def test_range_validation_error_builds_a_400_validation_error_with_the_problem() -> None:
    error = range_validation_error(FieldProblem("first_sentence_idx", "이유"))

    assert isinstance(error, AppError)
    assert error.status_code == 400
    assert error.code == "VALIDATION_ERROR"
    assert error.message == "요청 형식이 올바르지 않습니다."
    assert error.detail == [{"field": "first_sentence_idx", "reason": "이유"}]


def test_range_validation_error_keeps_the_problems_in_the_order_given() -> None:
    error = range_validation_error(
        FieldProblem("last_sentence_idx", "뒤의 이유"),
        FieldProblem("first_sentence_idx", "앞의 이유"),
    )

    assert error.detail == [
        {"field": "last_sentence_idx", "reason": "뒤의 이유"},
        {"field": "first_sentence_idx", "reason": "앞의 이유"},
    ]


def test_range_validation_error_without_a_problem_is_refused() -> None:
    # detail이 빈 검증 오류는 내지 않는다.
    with pytest.raises(ValueError):
        range_validation_error()


RANGE_ERROR_ROUTE = "/api/_test/range-error"
FORMAT_ERROR_ROUTE = "/api/_test/format-error"


def build_range_app() -> FastAPI:
    """create_app()에 범위 위반을 던지는 경로와, 정수 쿼리 매개변수를 받는 경로를 붙인다."""
    app = create_app()

    @app.get(RANGE_ERROR_ROUTE)
    def raise_range_error() -> None:
        raise range_validation_error(
            FieldProblem("first_sentence_idx", "챕터의 범위를 벗어났습니다.")
        )

    @app.get(FORMAT_ERROR_ROUTE)
    def take_an_integer(limit: int) -> dict[str, int]:
        return {"limit": limit}

    return app


def test_range_validation_error_answers_like_the_format_check() -> None:
    with TestClient(build_range_app(), headers=SAME_ORIGIN) as client:
        range_response = client.get(RANGE_ERROR_ROUTE)
        format_response = client.get(FORMAT_ERROR_ROUTE, params={"limit": "not-a-number"})

    assert range_response.status_code == format_response.status_code == 400
    range_body = range_response.json()
    format_body = format_response.json()
    for body in (range_body, format_body):
        assert set(body) == {"code", "message", "detail"}
        assert isinstance(body["detail"], list) and body["detail"]
        for item in body["detail"]:
            assert set(item) == {"field", "reason"}
            assert isinstance(item["field"], str)
            assert isinstance(item["reason"], str)
    assert range_body["code"] == format_body["code"] == "VALIDATION_ERROR"
    assert range_body["message"] == format_body["message"]
    assert range_body["detail"] == [
        {"field": "first_sentence_idx", "reason": "챕터의 범위를 벗어났습니다."}
    ]


# --- 바깥 서비스의 실패 (T6.8.1) ---------------------------------------------------------
# 백엔드가 바깥 서비스에 닿지 못했거나 그 서비스가 오류를 응답했을 때의 502. 공통 층의 오류이므로
# 문구에 서비스의 이름을 적지 않는다. 같은 code는 앱 전체에서 ErrorKind 하나로 정의하므로,
# 상태만으로 code가 정해지는 HTTP 예외 502도 이 ErrorKind의 code와 message를 쓴다(ADR-052,
# API.md 2.3절).

BAD_GATEWAY_ROUTE = "/api/_test/bad-gateway"


def bad_gateway_app() -> FastAPI:
    app = create_app()

    @app.get(BAD_GATEWAY_ROUTE)
    def unreachable() -> dict[str, str]:
        raise BAD_GATEWAY.error()

    return app


def test_bad_gateway_is_a_502_with_its_own_code_and_a_fixed_korean_sentence() -> None:
    assert (BAD_GATEWAY.status_code, BAD_GATEWAY.code) == (502, "BAD_GATEWAY")
    assert BAD_GATEWAY.detail_items is None
    assert_korean_sentence(BAD_GATEWAY.message)
    assert_korean_sentence(BAD_GATEWAY.when)
    # 공통 층의 오류다. 서비스의 이름은 문구 어디에도 없다.
    for text in (BAD_GATEWAY.message, BAD_GATEWAY.when):
        assert "spotify" not in text.lower()


def test_bad_gateway_raised_by_a_route_answers_with_code_and_message_only() -> None:
    with TestClient(bad_gateway_app()) as client:
        raised = client.get(BAD_GATEWAY_ROUTE)
    built = BAD_GATEWAY.response()

    expected = {"code": "BAD_GATEWAY", "message": BAD_GATEWAY.message}
    assert raised.status_code == built.status_code == 502
    assert raised.json() == expected
    assert json.loads(bytes(built.body)) == expected


@pytest.mark.parametrize("source", ["fastapi-http", "starlette-http"])
def test_http_502_takes_code_and_message_from_the_bad_gateway_error_kind(
    server_error_client: TestClient, source: str
) -> None:
    response = server_error_client.get(f"/test/{source}/502")
    # 표에 없는 상태의 문구. 502가 표에 없으면 이 문구로 나가므로 BAD_GATEWAY의 문구와 달라야 한다.
    other = server_error_client.get(f"/test/{source}/409")

    assert response.status_code == 502
    assert response.json() == {"code": BAD_GATEWAY.code, "message": BAD_GATEWAY.message}
    assert BAD_GATEWAY.message != other.json()["message"]
    assert RAW_HTTP_DETAIL not in response.text
