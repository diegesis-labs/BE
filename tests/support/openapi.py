"""OpenAPI 문서를 읽는 테스트 도구. 문서가 적은 오류와 실제 응답을 대조할 때 쓴다(ADR-052).

이 도우미의 약속은 tests/support/test_openapi.py가 본다. 대조 함수가 아무것도 걸러 내지 못하면
그것을 쓰는 테스트가 모두 초록이 되기 때문이다.

- 문서의 스키마는 FastAPI가 만드는 모양(JSON Schema의 일부)만 다룬다. $ref, anyOf, const,
  type(object, array, string, integer, number, boolean, null), properties, required, items,
  format(date-time)이다. 값이 없으면 null로 담는 필드(str | None)는 FastAPI가 anyOf에 type이 null인
  갈래를 더해 싣는다. 모르는 키워드와 format을 만나면 건너뛰지 않고 예외를 낸다. 조용히 건너뛰면 그
  부분을 대조하지 않은 채 초록이 된다. 같은 이유로 type 없이 properties·required·items를 적은
  스키마와, type이 string이 아닌 스키마의 format에도 예외를 낸다.
- format이 date-time인 문자열은 시간대가 있는 ISO 8601 시각이어야 한다(RFC 3339). 응답의 시각이
  초 단위이고 Z로 끝나는지(ADR-055)는 이 대조가 아니라 그 경로의 테스트가 본다.
- 객체는 문서가 적지 않은 키를 가지면 어긋난 것으로 본다. 프론트엔드가 문서로 만든 타입에 그 키가
  없기 때문이다.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, cast

SCHEMA_PREFIX = "#/components/schemas/"
# 대조 함수가 아는 스키마의 키워드. 값의 모양을 바꾸지 않는 설명용 키워드도 함께 둔다.
_KNOWN_KEYWORDS = frozenset(
    {
        "$ref",
        "anyOf",
        "const",
        "type",
        "properties",
        "required",
        "items",
        "format",
        "title",
        "description",
    }
)
# type이 있어야 대조할 수 있는 키워드. type이 object나 array일 때에만 쓰인다.
_SHAPE_KEYWORDS = frozenset({"properties", "required", "items"})

Document = Mapping[str, Any]
Schema = Mapping[str, Any]


def operation(document: Document, method: str, path: str) -> Mapping[str, Any]:
    """문서의 operation 하나. method는 대소문자를 가리지 않는다."""
    return document["paths"][path][method.lower()]


def operations(document: Document) -> list[tuple[str, str, Mapping[str, Any]]]:
    """문서의 모든 operation을 (대문자 메서드, 경로, operation)으로 뽑는다."""
    return [
        (method.upper(), path, found)
        for path, methods in document["paths"].items()
        for method, found in methods.items()
    ]


def resolve(document: Document, schema: Schema) -> Schema:
    """$ref를 따라간 스키마. $ref가 없으면 그대로 돌려준다."""
    ref = schema.get("$ref")
    if ref is None:
        return schema
    assert isinstance(ref, str) and ref.startswith(SCHEMA_PREFIX), ref
    return document["components"]["schemas"][ref.removeprefix(SCHEMA_PREFIX)]


def response_schema(document: Document, response: Mapping[str, Any]) -> Schema:
    """응답 하나의 application/json 스키마."""
    return response["content"]["application/json"]["schema"]


def documented_codes(document: Document, response: Mapping[str, Any]) -> set[str]:
    """응답 하나가 적은 오류의 code. anyOf의 갈래마다 code가 값 하나로 고정되어 있어야 한다."""
    schema = resolve(document, response_schema(document, response))
    branches = schema.get("anyOf", [schema])
    codes: set[str] = set()
    for branch in branches:
        code = resolve(document, branch)["properties"]["code"]
        assert "const" in code, f"code가 값 하나로 고정되지 않았다: {code}"
        codes.add(code["const"])
    return codes


def documented_errors(document: Document, method: str, path: str) -> dict[int, set[str]]:
    """operation 하나가 적은 오류를 상태 코드마다 그 code의 집합으로 돌려준다. 400 이상만 본다."""
    responses = operation(document, method, path)["responses"]
    return {
        int(status): documented_codes(document, response)
        for status, response in responses.items()
        if status.isdigit() and int(status) >= 400
    }


def mismatches(document: Document, schema: Schema, value: object, where: str = "") -> list[str]:
    """value가 schema에 맞지 않는 곳. 맞으면 빈 목록이다."""
    unknown = set(schema) - _KNOWN_KEYWORDS
    if unknown:
        raise ValueError(f"대조할 줄 모르는 키워드 {sorted(unknown)} ({where or '최상위'})")
    if "$ref" in schema:
        return mismatches(document, resolve(document, schema), value, where)
    if "anyOf" in schema:
        found = [mismatches(document, branch, value, where) for branch in schema["anyOf"]]
        if any(not branch for branch in found):
            return []
        return [f"{where or '최상위'}: anyOf의 어느 갈래에도 맞지 않는다 {found}"]
    if "const" in schema and value != schema["const"]:
        return [f"{where or '최상위'}: {value!r}이 아니라 {schema['const']!r}여야 한다"]
    return _type_mismatches(document, schema, value, where)


def _type_mismatches(document: Document, schema: Schema, value: object, where: str) -> list[str]:
    kind = schema.get("type")
    label = where or "최상위"
    if "format" in schema and kind != "string":
        raise ValueError(f"type이 string이 아닌 스키마의 format은 대조할 줄 모른다 ({label})")
    if kind is None:
        shape = sorted(_SHAPE_KEYWORDS & set(schema))
        if shape:
            raise ValueError(f"type 없이 {shape}를 적은 스키마는 대조할 줄 모른다 ({label})")
        return []
    if kind == "string":
        if not isinstance(value, str):
            return [f"{label}: 문자열이 아니다 ({value!r})"]
        return _format_mismatches(schema.get("format"), value, label)
    if kind == "integer":
        is_integer = isinstance(value, int) and not isinstance(value, bool)
        return [] if is_integer else [f"{label}: 정수가 아니다 ({value!r})"]
    if kind == "number":
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        return [] if is_number else [f"{label}: 수가 아니다 ({value!r})"]
    if kind == "boolean":
        return [] if isinstance(value, bool) else [f"{label}: 불리언이 아니다 ({value!r})"]
    if kind == "null":
        return [] if value is None else [f"{label}: null이 아니다 ({value!r})"]
    if kind == "array":
        if not isinstance(value, list):
            return [f"{label}: 목록이 아니다 ({value!r})"]
        items = cast(list[object], value)
        return [
            problem
            for index, item in enumerate(items)
            for problem in mismatches(document, schema["items"], item, f"{label}[{index}]")
        ]
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{label}: 객체가 아니다 ({value!r})"]
        return _object_mismatches(document, schema, cast(dict[str, object], value), where)
    raise ValueError(f"대조할 줄 모르는 type {kind!r} ({label})")


def _format_mismatches(format_name: object, value: str, label: str) -> list[str]:
    """문자열 value가 format에 맞지 않는 곳. format이 없으면 빈 목록이다."""
    if format_name is None:
        return []
    if format_name != "date-time":
        raise ValueError(f"대조할 줄 모르는 format {format_name!r} ({label})")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return [f"{label}: date-time이 아니다 ({value!r})"]
    if "T" not in value or parsed.tzinfo is None:
        return [f"{label}: 시간대가 있는 date-time이 아니다 ({value!r})"]
    return []


def _object_mismatches(
    document: Document, schema: Schema, value: dict[str, object], where: str
) -> list[str]:
    properties: Mapping[str, Schema] = schema.get("properties", {})
    prefix = f"{where}." if where else ""
    required: list[str] = schema.get("required", [])
    problems = [f"{prefix}{key}: 필수인데 없다" for key in required if key not in value]
    problems += [f"{prefix}{key}: 문서에 없는 키다" for key in value if key not in properties]
    for key, item in value.items():
        if key in properties:
            problems += mismatches(document, properties[key], item, f"{prefix}{key}")
    return problems


def conforms_to_documented_error(
    document: Document, method: str, path: str, status: int, body: object
) -> list[str]:
    """실제 오류 응답(status, body)이 그 operation의 문서가 그 상태에 적은 스키마에 맞지 않는 곳."""
    responses = operation(document, method, path)["responses"]
    if str(status) not in responses:
        return [f"{method} {path}의 문서에 {status}가 없다"]
    return mismatches(document, response_schema(document, responses[str(status)]), body)
