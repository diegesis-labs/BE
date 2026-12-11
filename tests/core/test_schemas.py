"""여러 기능 폴더가 함께 쓰는 타입의 테스트 (TC-4.1.2, TC-4.1.3, TC-4.1.5, T6.2.3).

응답의 시각(UtcDateTime)은 ADR-055, 경로의 번호(PathInt)는 ADR-058, 두 타입을 두는 곳은 ADR-059다.
요청 본문의 정수(BodyInt)는 E6의 "못 박을 것"과 ADR-072를 따른다.
시험용 응답 형식과 경로는 이 파일 안에서만 선언하고 create_app()의 앱에 붙인다. app/ 아래에 두면
실제 서버에도 열린다. 경로의 번호가 정수가 아닐 때 400으로 바뀌는 것은 create_app()이 등록한
처리기의 일이므로, 처리기를 따로 건 앱이 아니라 실제 앱으로 본다.
"""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from app.core.json_body import json_body, json_body_openapi
from app.core.schemas import BodyInt, PathInt, UtcDateTime
from app.main import create_app
from tests.support.openapi import operation, resolve, response_schema
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.usefixtures("app_env")

STAMP_ROUTE = "/api/_test/stamps"
NUMBER_ROUTE = "/api/_test/numbers/{number_no}"
NUMBER_DIGITS_ROUTE = "/api/_test/numbers/{number_no}/digits"


class Stamp(BaseModel):
    """UtcDateTime 필드 하나를 가진 시험용 응답 형식."""

    at: UtcDateTime


def build_app(stamp: datetime | None = None) -> FastAPI:
    """create_app()의 앱에 시각을 내는 경로와 경로의 번호를 받는 경로를 붙인다."""
    app = create_app()

    @app.get(STAMP_ROUTE)
    def stamp_route() -> Stamp:
        assert stamp is not None
        return Stamp(at=stamp)

    @app.get(NUMBER_ROUTE)
    def number_route(number_no: PathInt) -> dict[str, int]:
        return {"number_no": number_no}

    # 4300자리를 넘는 정수는 문자열로 바꿀 수 없어서(sys.get_int_max_str_digits) 응답에 그대로 담지
    # 못한다. 받은 값을 문자열로 바꾸지 않고 알아볼 수 있는 값만 돌려준다.
    @app.get(NUMBER_DIGITS_ROUTE)
    def number_digits_route(number_no: PathInt) -> dict[str, int]:
        return {"bit_length": number_no.bit_length(), "last_nine": number_no % 10**9}

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app()) as test_client:
        yield test_client


# --- TC-4.1.2 --------------------------------------------------------------------

STAMPS_OF_ONE_SECOND = [
    pytest.param("2026-11-30T02:14:07.999999+00:00", id="microseconds-are-dropped-not-rounded"),
    pytest.param("2026-11-30T02:14:07+00:00", id="whole-second"),
    pytest.param("2026-11-30T11:14:07.5+09:00", id="other-zone-is-converted-to-utc"),
]


@pytest.mark.parametrize("given", STAMPS_OF_ONE_SECOND)
def test_utc_datetime_is_written_as_utc_seconds_ending_in_z(given: str) -> None:
    stamp = Stamp(at=datetime.fromisoformat(given))

    assert stamp.model_dump_json() == '{"at":"2026-11-30T02:14:07Z"}'


@pytest.mark.parametrize("given", STAMPS_OF_ONE_SECOND)
def test_route_responds_with_utc_seconds_ending_in_z(given: str) -> None:
    with TestClient(build_app(datetime.fromisoformat(given))) as client:
        response = client.get(STAMP_ROUTE)

    assert response.status_code == 200
    assert response.text == '{"at":"2026-11-30T02:14:07Z"}'


# --- TC-4.1.3 --------------------------------------------------------------------


def test_utc_datetime_rejects_a_datetime_without_time_zone() -> None:
    # 어느 시간대인지 모르는 값을 UTC인 것처럼 내면 안 된다(ADR-055).
    with pytest.raises(ValidationError) as raised:
        Stamp(at=datetime.fromisoformat("2026-11-30T02:14:07"))

    assert [error["loc"] for error in raised.value.errors()] == [("at",)]


def test_utc_datetime_keeps_the_time_zone_given_until_it_is_written() -> None:
    # 담을 때 값을 바꾸지 않는다. 바꾸는 것은 JSON으로 낼 때뿐이다(ADR-055).
    given = datetime.fromisoformat("2026-11-30T11:14:07.5+09:00")

    assert Stamp(at=given).at == given


@pytest.mark.parametrize("mode", ["validation", "serialization"])
def test_utc_datetime_json_schema_is_a_date_time_string(mode: Any) -> None:
    schema = Stamp.model_json_schema(mode=mode)["properties"]["at"]

    assert schema["type"] == "string"
    assert schema["format"] == "date-time"


def test_openapi_documents_utc_datetime_as_a_date_time_string(client: TestClient) -> None:
    # FastAPI는 응답의 스키마를 직렬화 기준으로 만든다.
    document = client.get("/api/openapi.json").json()

    ok = operation(document, "GET", STAMP_ROUTE)["responses"]["200"]
    at = resolve(document, response_schema(document, ok))["properties"]["at"]
    assert at["type"] == "string"
    assert at["format"] == "date-time"


# --- TC-4.1.5 --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "number_no"),
    [
        pytest.param("12", 12, id="positive"),
        pytest.param("0", 0, id="zero"),
        pytest.param("-3", -3, id="negative"),
        pytest.param("99999999999999999999", 99999999999999999999, id="beyond-64-bit"),
    ],
)
def test_path_int_accepts_digits_with_one_leading_minus(
    client: TestClient, given: str, number_no: int
) -> None:
    # 범위는 보지 않는다. 0, 음수, 큰 수는 정수가 아닌 값이 아니라 없는 대상이다(ADR-054).
    response = client.get(f"/api/_test/numbers/{given}")

    assert response.status_code == 200
    assert response.json() == {"number_no": number_no}


def test_path_int_accepts_more_digits_than_int_reads_from_a_string(client: TestClient) -> None:
    # int(str)는 4300자리를 넘는 문자열을 거부한다. 그대로 쓰면 숫자로만 적은 번호가 400이 된다.
    digits = "9" * 5000

    response = client.get(f"/api/_test/numbers/{digits}/digits")

    expected = 10**5000 - 1
    assert response.status_code == 200
    assert response.json() == {
        "bit_length": expected.bit_length(),
        "last_nine": expected % 10**9,
    }


@pytest.mark.parametrize(
    "given",
    [
        pytest.param("+1", id="leading-plus"),
        pytest.param("1.0", id="decimal-point"),
        pytest.param("1_0", id="underscore"),
        pytest.param("1e2", id="exponent"),
        pytest.param("abc", id="letters"),
        pytest.param("%201", id="leading-space"),
        pytest.param("1%20", id="trailing-space"),
        pytest.param("%EF%BC%91", id="full-width-digit"),
        pytest.param("--1", id="two-minuses"),
        pytest.param("-", id="minus-only"),
    ],
)
def test_path_int_rejects_any_other_notation_as_validation_error(
    client: TestClient, given: str
) -> None:
    # FastAPI의 기본 정수 해석은 +1, 1.0, 1_0, 공백이 붙은 1을 받는다(ADR-058). str.isdigit()와
    # 정규식의 \d는 전각 숫자도 숫자로 본다.
    response = client.get(f"/api/_test/numbers/{given}")

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert "number_no" in [item["field"] for item in body["detail"]]


def test_openapi_documents_path_int_as_an_integer(client: TestClient) -> None:
    document = client.get("/api/openapi.json").json()

    parameters = operation(document, "GET", NUMBER_ROUTE)["parameters"]
    assert [(item["name"], item["in"]) for item in parameters] == [("number_no", "path")]
    assert parameters[0]["schema"]["type"] == "integer"


# --- BodyInt (T6.2.3) ---------------------------------------------------------------

BODY_INT_ROUTE = "/api/_test/body-ints"
SAME_ORIGIN = {"Origin": TEST_FRONTEND_URL}
JSON = {"content-type": "application/json"}


class BodyNumber(BaseModel):
    """BodyInt 필드 하나를 가진 시험용 요청 형식."""

    value: BodyInt


def build_body_app(received: list[int]) -> FastAPI:
    """create_app()의 앱에 BodyNumber를 json_body로 받아 그 값을 되돌리는 경로를 붙인다.

    38자리의 정수처럼 64비트를 넘는 값도 JSON으로 되돌릴 수 있도록 문자열로 바꿔 돌려준다.
    """
    app = create_app()

    @app.post(BODY_INT_ROUTE, openapi_extra=json_body_openapi(BodyNumber))
    async def body_int_route(
        body: Annotated[BodyNumber, Depends(json_body(BodyNumber))],
    ) -> dict[str, str]:
        received.append(body.value)
        return {"type": type(body.value).__name__, "value": str(body.value)}

    return app


ACCEPTED_BODY_INTS = [
    pytest.param(1, id="one"),
    pytest.param(0, id="zero"),
    pytest.param(-1, id="negative"),
    pytest.param(2147483648, id="beyond-32-bit"),
    pytest.param(9223372036854775808, id="beyond-64-bit"),
    pytest.param(10**37 + 1234567, id="38-digits"),
]


@pytest.mark.parametrize("number", ACCEPTED_BODY_INTS)
def test_body_int_accepts_any_json_integer(number: int) -> None:
    # 범위는 보지 않는다. 없는 챕터의 번호는 400이 아니라 404이고, 그것을 가리는 곳은 service다
    # (ADR-072).
    received: list[int] = []
    content = b'{"value": ' + str(number).encode() + b"}"

    with TestClient(build_body_app(received), headers=SAME_ORIGIN) as client:
        response = client.post(BODY_INT_ROUTE, content=content, headers=JSON)

    assert response.status_code == 200, response.text
    assert response.json() == {"type": "int", "value": str(number)}
    assert received == [number]


@pytest.mark.parametrize(
    "notation",
    [
        pytest.param(b'"1"', id="string"),
        pytest.param(b"true", id="true"),
        pytest.param(b"false", id="false"),
        pytest.param(b"1.5", id="fraction"),
        pytest.param(b"1.0", id="integral-float"),
        pytest.param(b"1e2", id="exponent"),
        pytest.param(b"null", id="null"),
    ],
)
def test_body_int_rejects_anything_but_a_json_integer(notation: bytes) -> None:
    received: list[int] = []
    content = b'{"value": ' + notation + b"}"

    with TestClient(build_body_app(received), headers=SAME_ORIGIN) as client:
        response = client.post(BODY_INT_ROUTE, content=content, headers=JSON)

    assert response.status_code == 400, response.text
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert [item["field"] for item in body["detail"]] == ["value"]
    assert received == []


def test_openapi_documents_body_int_as_an_integer_without_bounds() -> None:
    with TestClient(build_body_app([])) as client:
        document = client.get("/api/openapi.json").json()

    request_body = operation(document, "POST", BODY_INT_ROUTE)["requestBody"]
    model = resolve(document, request_body["content"]["application/json"]["schema"])
    value = model["properties"]["value"]
    assert value["type"] == "integer"
    assert {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}.isdisjoint(value)
