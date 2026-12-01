"""tests/support/openapi.py의 약속. 대조 함수가 어긋난 값을 실제로 걸러 내는지 본다."""

from typing import Any

import pytest

from tests.support.openapi import documented_errors, mismatches

ITEM = {
    "type": "object",
    "properties": {
        "file": {"type": "string"},
        "line_no": {"type": "integer"},
        "reason": {"type": "string"},
    },
    "required": ["file", "reason"],
}
DOCUMENT: dict[str, Any] = {
    "paths": {
        "/x": {
            "post": {
                "responses": {
                    "200": {"description": "성공"},
                    "403": {
                        "description": "거절",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "anyOf": [
                                        {"$ref": "#/components/schemas/AResponse"},
                                        {"$ref": "#/components/schemas/BResponse"},
                                    ]
                                }
                            }
                        },
                    },
                    "422": {
                        "description": "묶음",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/CResponse"}
                            }
                        },
                    },
                }
            }
        }
    },
    "components": {
        "schemas": {
            "AResponse": {
                "type": "object",
                "properties": {"code": {"type": "string", "const": "A"}},
                "required": ["code"],
            },
            "BResponse": {
                "type": "object",
                "properties": {"code": {"type": "string", "const": "B"}},
                "required": ["code"],
            },
            "CResponse": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "const": "C"},
                    "detail": {"type": "array", "items": {"$ref": "#/components/schemas/Item"}},
                },
                "required": ["code", "detail"],
            },
            "Item": ITEM,
        }
    },
}
C_SCHEMA = {"$ref": "#/components/schemas/CResponse"}


def test_documented_errors_reads_codes_per_status_from_400_up() -> None:
    assert documented_errors(DOCUMENT, "POST", "/x") == {403: {"A", "B"}, 422: {"C"}}


def test_conforming_value_has_no_mismatch() -> None:
    value = {
        "code": "C",
        "detail": [{"file": "a", "reason": "r"}, {"file": "b", "line_no": 3, "reason": "r"}],
    }

    assert mismatches(DOCUMENT, C_SCHEMA, value) == []


@pytest.mark.parametrize(
    ("value", "where"),
    [
        ({"detail": []}, "code: 필수인데 없다"),
        ({"code": "D", "detail": []}, "code"),
        ({"code": "C", "detail": [], "extra": 1}, "extra: 문서에 없는 키다"),
        ({"code": "C", "detail": {}}, "detail: 목록이 아니다"),
        ({"code": "C", "detail": [{"file": "a"}]}, "detail[0].reason: 필수인데 없다"),
        ({"code": "C", "detail": [{"file": "a", "reason": "r", "line_no": "3"}]}, "line_no"),
        ({"code": "C", "detail": [{"file": "a", "reason": "r", "line_no": True}]}, "line_no"),
        ({"code": "C", "detail": [{"file": 1, "reason": "r"}]}, "detail[0].file"),
        ("C", "객체가 아니다"),
    ],
)
def test_each_kind_of_mismatch_is_reported(value: object, where: str) -> None:
    found = mismatches(DOCUMENT, C_SCHEMA, value)

    assert found, value
    assert any(where in problem for problem in found), found


def test_value_matching_no_branch_of_any_of_is_reported() -> None:
    schema = DOCUMENT["paths"]["/x"]["post"]["responses"]["403"]["content"]["application/json"]

    assert mismatches(DOCUMENT, schema["schema"], {"code": "A"}) == []
    assert mismatches(DOCUMENT, schema["schema"], {"code": "B"}) == []
    assert mismatches(DOCUMENT, schema["schema"], {"code": "C"}) != []


def test_unknown_keyword_is_an_error_rather_than_skipped() -> None:
    with pytest.raises(ValueError, match="minimum"):
        mismatches(DOCUMENT, {"type": "integer", "minimum": 1}, 0)


@pytest.mark.parametrize(
    "schema",
    [
        pytest.param({"properties": {"code": {"type": "string"}}}, id="properties"),
        pytest.param({"required": ["code"]}, id="required"),
        pytest.param({"items": {"type": "string"}}, id="items"),
    ],
)
def test_schema_describing_a_shape_without_type_is_an_error_rather_than_skipped(
    schema: dict[str, Any],
) -> None:
    """type 없이 properties·required·items를 적은 스키마는 예외를 낸다(4차 리뷰 TST-6).

    건너뛰면 문서가 type을 빠뜨렸을 때, 그 아래의 필수 키와 문서에 없는 키를 보지 않은 채
    초록이 된다.
    """
    with pytest.raises(ValueError, match="type"):
        mismatches(DOCUMENT, schema, {"code": 1, "extra": 2})
