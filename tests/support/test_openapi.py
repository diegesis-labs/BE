"""tests/support/openapi.py의 약속. 대조 함수가 어긋난 값을 실제로 걸러 내는지 본다."""

from typing import Any

import pytest

from tests.support.openapi import conforms_to_documented_error, documented_errors, mismatches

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
            "BookShape": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "const": "book"},
                    "book": {"type": "string"},
                },
                "required": ["kind", "book"],
            },
            "MusicShape": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "const": "music"},
                    "music": {"type": "integer"},
                },
                "required": ["kind", "music"],
            },
            # kind를 고정하지 않아 BookShape와 함께 맞을 수 있는 모양.
            "LooseShape": {
                "type": "object",
                "properties": {"kind": {"type": "string"}, "book": {"type": "string"}},
                "required": ["kind"],
            },
        }
    },
}
C_SCHEMA = {"$ref": "#/components/schemas/CResponse"}
BOOK_REF = "#/components/schemas/BookShape"
MUSIC_REF = "#/components/schemas/MusicShape"
LOOSE_REF = "#/components/schemas/LooseShape"
# FastAPI가 Field(discriminator=...)로 선언한 합을 싣는 모양.
UNION = {
    "oneOf": [{"$ref": BOOK_REF}, {"$ref": MUSIC_REF}],
    "title": "Response",
    "discriminator": {"propertyName": "kind", "mapping": {"book": BOOK_REF, "music": MUSIC_REF}},
}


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
        # 값이 null이어도 문서의 type과 견준다(4차 리뷰 TST-6).
        ({"code": None, "detail": []}, "code"),
        ({"code": "C", "detail": [{"file": "a", "reason": "r", "line_no": None}]}, "line_no"),
        ({"code": "C", "detail": None}, "detail: 목록이 아니다"),
        (None, "객체가 아니다"),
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


NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}


def test_null_type_accepts_only_null() -> None:
    """type이 null인 스키마는 null만 받는다. 값이 없으면 null로 담는 필드를 대조할 때 쓴다."""
    assert mismatches(DOCUMENT, {"type": "null"}, None) == []
    for value in ("", 0, False, [], {}):
        found = mismatches(DOCUMENT, {"type": "null"}, value)
        assert any("null이 아니다" in problem for problem in found), (value, found)


def test_nullable_field_accepts_its_type_or_null_but_nothing_else() -> None:
    assert mismatches(DOCUMENT, NULLABLE_STRING, "견본 작가") == []
    assert mismatches(DOCUMENT, NULLABLE_STRING, None) == []
    assert mismatches(DOCUMENT, NULLABLE_STRING, 1) != []


def test_number_type_accepts_integers_and_reals_but_not_booleans_or_strings() -> None:
    """type이 number인 스키마는 정수와 실수를 받는다. 평가 라벨(float | None)을 대조할 때 쓴다."""
    for value in (0.25, -0.5, 0, 3):
        assert mismatches(DOCUMENT, {"type": "number"}, value) == [], value
    for value in (True, "0.25", None, [0.25]):
        found = mismatches(DOCUMENT, {"type": "number"}, value)
        assert any("수가 아니다" in problem for problem in found), (value, found)


def test_boolean_type_accepts_only_booleans() -> None:
    """type이 boolean인 스키마는 true와 false만 받는다. 0과 1, 문자열은 받지 않는다."""
    for value in (True, False):
        assert mismatches(DOCUMENT, {"type": "boolean"}, value) == [], value
    for value in (0, 1, "true", None):
        found = mismatches(DOCUMENT, {"type": "boolean"}, value)
        assert any("불리언이 아니다" in problem for problem in found), (value, found)


DATE_TIME = {"type": "string", "format": "date-time"}


@pytest.mark.parametrize("value", ["2026-12-01T12:05:00Z", "2026-12-01T12:05:00.123456+09:00"])
def test_date_time_format_accepts_a_date_time_with_an_offset(value: str) -> None:
    assert mismatches(DOCUMENT, DATE_TIME, value) == []


@pytest.mark.parametrize(
    "value",
    [
        # 시간대가 없으면 어느 시각인지 모른다(RFC 3339는 시간대를 요구한다).
        "2026-12-01T12:05:00",
        "2026-12-01",
        "12:05:00Z",
        "어제",
        "",
    ],
)
def test_date_time_format_rejects_strings_that_are_not_date_times_with_an_offset(
    value: str,
) -> None:
    found = mismatches(DOCUMENT, DATE_TIME, value)

    assert any("date-time" in problem for problem in found), (value, found)


def test_date_time_format_still_checks_the_type() -> None:
    found = mismatches(DOCUMENT, DATE_TIME, 1764590700)

    assert any("문자열이 아니다" in problem for problem in found), found


def test_format_without_string_type_is_an_error_rather_than_skipped() -> None:
    with pytest.raises(ValueError, match="format"):
        mismatches(DOCUMENT, {"format": "date-time"}, "2026-12-01T12:05:00Z")


def test_unknown_format_is_an_error_rather_than_skipped() -> None:
    with pytest.raises(ValueError, match="email"):
        mismatches(DOCUMENT, {"type": "string", "format": "email"}, "a@example.com")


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


def test_status_the_document_does_not_list_is_reported() -> None:
    """실제 응답의 상태가 그 operation의 문서에 없으면 어긋난 것이다(4차 리뷰 TST-6).

    건너뛰면 문서가 오류 하나를 빠뜨려도 그 응답을 대조하는 테스트가 초록이 된다.
    """
    found = conforms_to_documented_error(DOCUMENT, "POST", "/x", 500, {"code": "A"})

    assert found, found
    assert any("500" in problem for problem in found), found
    assert conforms_to_documented_error(DOCUMENT, "POST", "/x", 403, {"code": "A"}) == []


# --- oneOf와 discriminator ------------------------------------------------------


def test_value_matching_its_branch_of_a_discriminated_union_has_no_mismatch() -> None:
    assert mismatches(DOCUMENT, UNION, {"kind": "book", "book": "b"}) == []
    assert mismatches(DOCUMENT, UNION, {"kind": "music", "music": 3}) == []


@pytest.mark.parametrize(
    ("value", "where"),
    [
        # 다른 갈래의 키를 null로 담아도 어긋난다. 문서에 없는 키다.
        ({"kind": "music", "music": 3, "book": None}, "book: 문서에 없는 키다"),
        ({"kind": "music", "music": 3, "book": "b"}, "book: 문서에 없는 키다"),
        # 가르는 값이 가리키는 갈래의 필드가 없다.
        ({"kind": "music", "book": "b"}, "music: 필수인데 없다"),
        ({"kind": "music", "music": "3"}, "music"),
        ({"kind": "audio", "music": 3}, "kind"),
        ({"kind": 1, "music": 3}, "kind"),
        ({"music": 3}, "kind"),
        ("music", "객체가 아니다"),
        (None, "객체가 아니다"),
    ],
)
def test_each_kind_of_discriminated_union_mismatch_is_reported(value: object, where: str) -> None:
    found = mismatches(DOCUMENT, UNION, value)

    assert found, value
    assert any(where in problem for problem in found), found


def test_one_of_requires_exactly_one_matching_branch() -> None:
    """discriminator가 없는 oneOf는 갈래 하나에만 맞아야 한다. 둘에 함께 맞거나 하나도 맞지 않으면
    어긋난다.
    """
    one_of = {"oneOf": [{"$ref": BOOK_REF}, {"$ref": LOOSE_REF}]}

    assert mismatches(DOCUMENT, one_of, {"kind": "other"}) == []
    both = mismatches(DOCUMENT, one_of, {"kind": "book", "book": "b"})
    assert any("2개" in problem for problem in both), both
    none = mismatches(DOCUMENT, one_of, {"book": "b"})
    assert any("어느 갈래에도" in problem for problem in none), none


def test_discriminated_union_also_requires_exactly_one_matching_branch() -> None:
    """가르는 값이 가리키는 갈래에 맞더라도, 다른 갈래에도 함께 맞으면 oneOf에 어긋난다."""
    union = {
        "oneOf": [{"$ref": BOOK_REF}, {"$ref": LOOSE_REF}],
        "discriminator": {
            "propertyName": "kind",
            "mapping": {"book": BOOK_REF, "loose": LOOSE_REF},
        },
    }

    found = mismatches(DOCUMENT, union, {"kind": "book", "book": "b"})

    assert any("2개" in problem for problem in found), found


@pytest.mark.parametrize(
    ("schema", "match"),
    [
        pytest.param(
            {"discriminator": {"propertyName": "kind", "mapping": {"book": BOOK_REF}}},
            "discriminator",
            id="discriminator-without-one-of",
        ),
        pytest.param(
            {"oneOf": [{"$ref": BOOK_REF}], "discriminator": {"propertyName": "kind"}},
            "mapping",
            id="discriminator-without-mapping",
        ),
        pytest.param(
            {
                "oneOf": [{"$ref": BOOK_REF}],
                "discriminator": {
                    "propertyName": "kind",
                    "mapping": {"book": BOOK_REF, "music": MUSIC_REF},
                },
            },
            "oneOf",
            id="mapping-outside-one-of",
        ),
        pytest.param(
            {
                "oneOf": [{"$ref": BOOK_REF}],
                "discriminator": {
                    "propertyName": "kind",
                    "mapping": {"book": BOOK_REF},
                    "x-extra": True,
                },
            },
            "x-extra",
            id="unknown-discriminator-key",
        ),
    ],
)
def test_discriminator_it_cannot_check_is_an_error_rather_than_skipped(
    schema: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        mismatches(DOCUMENT, schema, {"kind": "book", "book": "b"})


# --- format: uuid와 enum (위치 알림의 play 응답이 쓴다) -------------------------------------

UUID_SCHEMA = {"type": "string", "format": "uuid"}
REASON_SCHEMA = {"type": "string", "enum": ["designated", "embedding"]}
LOWER_UUID = "2f6c1d7e-9a4b-4c3d-8e5f-6a7b8c9d0e1f"


def test_uuid_format_accepts_the_lowercase_hyphenated_notation() -> None:
    assert mismatches(DOCUMENT, UUID_SCHEMA, LOWER_UUID) == []


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("abc", id="not-a-uuid"),
        pytest.param("", id="empty"),
        pytest.param(LOWER_UUID.upper(), id="uppercase"),
        pytest.param(LOWER_UUID.replace("-", ""), id="no-hyphens"),
        pytest.param("{" + LOWER_UUID + "}", id="braces"),
        pytest.param("urn:uuid:" + LOWER_UUID, id="urn"),
        pytest.param(LOWER_UUID + "0", id="one-char-longer"),
    ],
)
def test_uuid_format_rejects_anything_but_the_lowercase_hyphenated_notation(value: str) -> None:
    """uuid.UUID가 읽더라도 다시 문자열로 바꾼 것이 받은 값과 다르면 어긋난 것이다."""
    found = mismatches(DOCUMENT, UUID_SCHEMA, value)

    assert any("uuid" in problem for problem in found), (value, found)


def test_uuid_format_still_checks_the_type() -> None:
    found = mismatches(DOCUMENT, UUID_SCHEMA, 123)

    assert any("문자열이 아니다" in problem for problem in found), found


@pytest.mark.parametrize("value", ["designated", "embedding"])
def test_enum_accepts_each_listed_value(value: str) -> None:
    assert mismatches(DOCUMENT, REASON_SCHEMA, value) == []


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("random", id="not-listed"),
        pytest.param("", id="empty"),
        pytest.param("Designated", id="other-case"),
        pytest.param(None, id="null"),
    ],
)
def test_enum_rejects_values_that_are_not_listed(value: object) -> None:
    found = mismatches(DOCUMENT, REASON_SCHEMA, value)

    assert any("가운데 하나여야 한다" in problem for problem in found), (value, found)


def test_enum_compares_the_type_as_well_as_the_value() -> None:
    """true는 1과 같다고 보는 파이썬의 비교로 견주면 1만 받는 목록이 true를 받는다."""
    assert mismatches(DOCUMENT, {"enum": [1]}, 1) == []
    assert mismatches(DOCUMENT, {"enum": [1]}, True) != []


def test_enum_value_of_the_wrong_type_is_reported() -> None:
    """목록에 든 값이어도 type이 맞지 않으면 어긋난 것이다."""
    found = mismatches(DOCUMENT, {"type": "integer", "enum": [1, "1"]}, "1")

    assert any("정수가 아니다" in problem for problem in found), found
