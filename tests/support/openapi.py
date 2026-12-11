"""OpenAPI 문서를 읽는 테스트 도구. 문서가 적은 오류와 실제 응답을 대조할 때 쓴다(ADR-052).

이 도우미의 약속은 tests/support/test_openapi.py가 본다. 대조 함수가 아무것도 걸러 내지 못하면
그것을 쓰는 테스트가 모두 초록이 되기 때문이다.

- 문서의 스키마는 FastAPI가 만드는 모양(JSON Schema의 일부)만 다룬다. $ref, anyOf, oneOf,
  discriminator, const, enum, type(object, array, string, integer, number, boolean, null),
  properties, required, items, format(date-time, uuid)이다. 값이 없으면 null로 담는 필드
  (str | None)는 FastAPI가 anyOf에 type이 null인 갈래를 더해 싣는다. 모르는 키워드와 format을 만나면
  건너뛰지 않고 예외를 낸다. 조용히 건너뛰면 그 부분을 대조하지 않은 채 초록이 된다. 같은 이유로
  type 없이 properties·required·items를 적은 스키마와, type이 string이 아닌 스키마의 format에도
  예외를 낸다.
- oneOf는 값이 갈래 하나에만 맞아야 한다. 둘 이상에 함께 맞아도 어긋난 것이다. 판별 필드로 갈리는
  합(Field(discriminator=...))은 FastAPI가 oneOf에 discriminator(propertyName, mapping)를 붙여
  싣는다. 이때 값은 객체이고, 판별 필드의 값이 mapping에 있으며, 그 값이 가리키는 갈래에 맞아야
  한다. discriminator는 oneOf와 함께 있고, mapping을 적었고, mapping이 oneOf의 갈래만 가리킬
  때에만 대조한다. 그 밖의 모양은 예외를 낸다.
- format이 date-time인 문자열은 시간대가 있는 ISO 8601 시각이어야 한다(RFC 3339). 응답의 시각이
  초 단위이고 Z로 끝나는지(ADR-055)는 이 대조가 아니라 그 경로의 테스트가 본다.
- format이 uuid인 문자열은 uuid.UUID로 읽히고, 읽은 값을 다시 문자열로 바꾼 것이 받은 값과 같아야
  한다. 곧 하이픈이 든 소문자의 표기(8-4-4-4-12)만 맞다. 대문자, 하이픈이 없는 표기, 중괄호나
  urn:uuid:를 붙인 표기는 uuid.UUID가 읽더라도 어긋난 것이다. Pydantic이 UUID를 JSON으로 낼 때의
  표기가 이것이기 때문이다.
- enum은 값이 그 목록 가운데 하나여야 한다. 값과 타입이 함께 같아야 하므로 true는 1의 자리에
  맞지 않는다. type이 함께 있으면 type도 대조한다.
- 객체는 문서가 적지 않은 키를 가지면 어긋난 것으로 본다. 프론트엔드가 문서로 만든 타입에 그 키가
  없기 때문이다.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast

SCHEMA_PREFIX = "#/components/schemas/"
# 대조 함수가 아는 스키마의 키워드. 값의 모양을 바꾸지 않는 설명용 키워드도 함께 둔다.
_KNOWN_KEYWORDS = frozenset(
    {
        "$ref",
        "anyOf",
        "oneOf",
        "discriminator",
        "const",
        "enum",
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
# discriminator가 적을 수 있는 키 가운데 대조 함수가 아는 것.
_DISCRIMINATOR_KEYS = frozenset({"propertyName", "mapping"})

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
    if "discriminator" in schema and "oneOf" not in schema:
        raise ValueError(f"oneOf 없이 적은 discriminator는 대조할 줄 모른다 ({where or '최상위'})")
    if "oneOf" in schema:
        return _one_of_mismatches(document, schema, value, where)
    if "anyOf" in schema:
        found = [mismatches(document, branch, value, where) for branch in schema["anyOf"]]
        if any(not branch for branch in found):
            return []
        return [f"{where or '최상위'}: anyOf의 어느 갈래에도 맞지 않는다 {found}"]
    if "const" in schema and value != schema["const"]:
        return [f"{where or '최상위'}: {value!r}이 아니라 {schema['const']!r}여야 한다"]
    if "enum" in schema and not _in_enum(value, schema["enum"]):
        return [f"{where or '최상위'}: {value!r}은 {schema['enum']!r} 가운데 하나여야 한다"]
    return _type_mismatches(document, schema, value, where)


def _in_enum(value: object, allowed: Sequence[object]) -> bool:
    """value가 allowed의 값 가운데 하나인가. 값과 타입이 함께 같아야 한다(True는 1이 아니다)."""
    return any(type(item) is type(value) and item == value for item in allowed)


def _one_of_mismatches(document: Document, schema: Schema, value: object, where: str) -> list[str]:
    """value가 oneOf의 스키마에 맞지 않는 곳. 갈래 하나에만 맞아야 하고, discriminator가 있으면 판별
    필드의 값이 가리키는 갈래에 맞아야 한다.
    """
    label = where or "최상위"
    problems: list[str] = []
    if "discriminator" in schema:
        problems += _discriminator_mismatches(document, schema, value, where)
    found = [mismatches(document, branch, value, where) for branch in schema["oneOf"]]
    matched = sum(1 for branch in found if not branch)
    if matched == 0:
        problems.append(f"{label}: oneOf의 어느 갈래에도 맞지 않는다 {found}")
    elif matched > 1:
        problems.append(f"{label}: oneOf의 갈래 하나에만 맞아야 하는데 {matched}개에 맞는다")
    return problems


def _discriminator_mismatches(
    document: Document, schema: Schema, value: object, where: str
) -> list[str]:
    """value가 discriminator에 맞지 않는 곳. 판별 필드의 값이 가리키는 갈래로 대조한다."""
    label = where or "최상위"
    discriminator: Mapping[str, Any] = schema["discriminator"]
    unknown = set(discriminator) - _DISCRIMINATOR_KEYS
    if unknown:
        raise ValueError(f"discriminator의 대조할 줄 모르는 키 {sorted(unknown)} ({label})")
    mapping: Mapping[str, str] | None = discriminator.get("mapping")
    if mapping is None:
        raise ValueError(f"mapping 없이 적은 discriminator는 대조할 줄 모른다 ({label})")
    branch_refs = {branch.get("$ref") for branch in schema["oneOf"]}
    outside = sorted(ref for ref in mapping.values() if ref not in branch_refs)
    if outside:
        raise ValueError(f"discriminator의 mapping이 oneOf에 없는 {outside}를 가리킨다 ({label})")
    if not isinstance(value, dict):
        return [f"{label}: 객체가 아니다 ({value!r})"]
    fields = cast(dict[str, object], value)
    name: str = discriminator["propertyName"]
    path = f"{where}.{name}" if where else name
    if name not in fields:
        return [f"{path}: 갈래를 가르는 필드인데 없다"]
    kind = fields[name]
    if not isinstance(kind, str) or kind not in mapping:
        return [f"{path}: discriminator의 mapping에 없는 값이다 ({kind!r})"]
    problems = mismatches(document, {"$ref": mapping[kind]}, value, where)
    if problems:
        return [f"{path}: {kind!r}이 가리키는 갈래에 맞지 않는다", *problems]
    return []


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
    if format_name == "uuid":
        return _uuid_mismatches(value, label)
    if format_name != "date-time":
        raise ValueError(f"대조할 줄 모르는 format {format_name!r} ({label})")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return [f"{label}: date-time이 아니다 ({value!r})"]
    if "T" not in value or parsed.tzinfo is None:
        return [f"{label}: 시간대가 있는 date-time이 아니다 ({value!r})"]
    return []


def _uuid_mismatches(value: str, label: str) -> list[str]:
    """문자열 value가 하이픈이 든 소문자의 UUID 표기가 아닌 곳. 맞으면 빈 목록이다."""
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return [f"{label}: uuid가 아니다 ({value!r})"]
    if str(parsed) != value:
        return [f"{label}: 하이픈이 든 소문자의 uuid 표기가 아니다 ({value!r})"]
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
