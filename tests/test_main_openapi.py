"""앱의 모든 경로가 OpenAPI 문서에 자신이 낼 수 있는 오류를 싣는지 확인한다(TC-3.5.14, ADR-052).

경로는 손으로 나열하지 않고 create_app()이 만든 문서에서 뽑는다. 그래서 이후 Epic이 경로를 더하면
이 테스트가 그 경로를 저절로 검사한다. 지금 있는 경로마다 무엇이 실려야 하는지는
EXPECTED_ERRORS에 적고, 관문을 건 경로를 더했을 때 그 오류가 저절로 실리는지는
tests/support/gated_app.py의 앱으로 본다.

적재 경로의 200이 두 모양의 합으로 실리는지(TC-5.4.23)도 여기서 본다.

실제 응답이 문서의 스키마에 맞는지는 그 경로의 테스트가 본다(tests/admin/test_router.py,
tests/admin/test_router_music_integration.py, tests/admin/test_tracks_router.py,
tests/admin/test_tracks_router_integration.py,
tests/auth/test_router.py, tests/books/test_router.py, tests/books/test_router_integration.py,
tests/recommendation/test_router.py, tests/recommendation/test_router_integration.py,
tests/spotify/test_router.py, tests/spotify/test_router_integration.py).
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.support.gated_app import ADMIN_ROUTE, USER_ROUTE, create_gated_app
from tests.support.openapi import (
    documented_errors,
    operation,
    operations,
    resolve,
    response_schema,
)

pytestmark = pytest.mark.usefixtures("app_env")

# 출처를 확인하지 않는 메서드(docs/API.md 2.4절). 이 메서드의 경로에는 ORIGIN_MISMATCH가 없다.
READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

INTERNAL_ERROR = {500: {"INTERNAL_ERROR"}}
# 사용자 관문(require_user)이 내는 오류와 500.
USER_GATE_ERRORS = {401: {"NOT_AUTHENTICATED"}, 403: {"NOT_ALLOWED"}, **INTERNAL_ERROR}
# 관리자 관문(require_admin)이 내는 오류와 500. 관리자 관문은 사용자 관문을 먼저 거친다.
ADMIN_GATE_ERRORS = {
    401: {"NOT_AUTHENTICATED"},
    403: {"NOT_ALLOWED", "ADMIN_ONLY"},
    **INTERNAL_ERROR,
}
# 지금 있는 경로마다 문서에 실려야 하는 오류. 상태 코드마다 그 code의 집합이다.
EXPECTED_ERRORS: dict[tuple[str, str], dict[int, set[str]]] = {
    ("GET", "/api/health"): INTERNAL_ERROR,
    ("GET", "/api/auth/google/login"): INTERNAL_ERROR,
    ("GET", "/api/auth/google/callback"): INTERNAL_ERROR,
    ("POST", "/api/auth/logout"): {403: {"ORIGIN_MISMATCH"}, **INTERNAL_ERROR},
    ("GET", "/api/me"): {401: {"NOT_AUTHENTICATED"}, 403: {"NOT_ALLOWED"}, **INTERNAL_ERROR},
    ("POST", "/api/admin/bundles"): {
        400: {"VALIDATION_ERROR"},
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED", "ADMIN_ONLY", "ORIGIN_MISMATCH"},
        413: {"CONTENT_TOO_LARGE"},
        422: {"BUNDLE_INVALID"},
        **INTERNAL_ERROR,
    },
    # 책 정보의 book_id는 제약 없는 문자열이라서 검증이 실패할 수 없으므로 400이 없다(ADR-057).
    ("GET", "/api/books"): USER_GATE_ERRORS,
    ("GET", "/api/books/{book_id}"): {**USER_GATE_ERRORS, 404: {"NOT_FOUND"}},
    ("GET", "/api/books/{book_id}/chapters/{chapter_no}"): {
        **USER_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        404: {"NOT_FOUND"},
    },
    ("PUT", "/api/books/{book_id}/last-position"): {
        **USER_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
    },
    # 위치 알림(API.md 4.7절). 범위 위반의 400은 형식의 400과 같은 code다.
    ("POST", "/api/books/{book_id}/position"): {
        **USER_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
    },
    # 반응 기록(API.md 4.8절). 없는 기록과 다른 사용자의 기록은 같은 404다.
    ("POST", "/api/recommendations/{id}/events"): {
        **USER_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
    },
    # 관리자용 책 조회(API.md 4.11절). 400은 version_no를 받는 두 경로에만 있다(ADR-057).
    ("GET", "/api/admin/books"): ADMIN_GATE_ERRORS,
    ("GET", "/api/admin/books/{book_id}"): {**ADMIN_GATE_ERRORS, 404: {"NOT_FOUND"}},
    ("GET", "/api/admin/books/{book_id}/versions/{version_no}"): {
        **ADMIN_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        404: {"NOT_FOUND"},
    },
    ("GET", "/api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}"): {
        **ADMIN_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        404: {"NOT_FOUND"},
    },
    # 관리자용 곡 조회(API.md 4.12절). 404는 곡과 버전의 경로에, 400은 쿼리를 받는 목록과
    # version_no를 받는 버전의 경로에만 있다. 곡 하나의 track_id는 제약 없는 문자열이다(ADR-057).
    ("GET", "/api/admin/tracks"): {**ADMIN_GATE_ERRORS, 400: {"VALIDATION_ERROR"}},
    ("GET", "/api/admin/tracks/{track_id}"): {**ADMIN_GATE_ERRORS, 404: {"NOT_FOUND"}},
    ("GET", "/api/admin/tracks/{track_id}/versions/{version_no}"): {
        **ADMIN_GATE_ERRORS,
        400: {"VALIDATION_ERROR"},
        404: {"NOT_FOUND"},
    },
    # Spotify 연결(API.md 4.13절). 본문과 매개변수가 없고 콜백의 쿼리는 선택이므로 네 경로 모두
    # 400이 없다(ADR-057). 설정이 맞지 않을 때의 500은 앱 전체의 500과 같은 code다.
    ("POST", "/api/spotify/connect"): {
        **USER_GATE_ERRORS,
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
    },
    ("GET", "/api/spotify/callback"): USER_GATE_ERRORS,
    ("POST", "/api/spotify/token"): {
        **USER_GATE_ERRORS,
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"SPOTIFY_NOT_CONNECTED"},
        502: {"BAD_GATEWAY"},
    },
    ("DELETE", "/api/spotify/connection"): {
        **USER_GATE_ERRORS,
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
    },
}


def openapi_document(client: TestClient) -> dict[str, Any]:
    return client.get("/api/openapi.json").json()


@pytest.fixture
def document() -> dict[str, Any]:
    with TestClient(create_app()) as client:
        return openapi_document(client)


@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED_ERRORS))
def test_each_route_documents_exactly_the_errors_it_can_return(
    document: dict[str, Any], method: str, path: str
) -> None:
    assert documented_errors(document, method, path) == EXPECTED_ERRORS[(method, path)]


def test_every_operation_documents_internal_error(document: dict[str, Any]) -> None:
    found = operations(document)

    assert {(method, path) for method, path, _ in found} >= set(EXPECTED_ERRORS)
    for method, path, _ in found:
        assert documented_errors(document, method, path).get(500) == {"INTERNAL_ERROR"}, path


def test_only_state_changing_operations_document_origin_mismatch(
    document: dict[str, Any],
) -> None:
    for method, path, _ in operations(document):
        codes = documented_errors(document, method, path).get(403, set())
        if method in READ_ONLY_METHODS:
            assert "ORIGIN_MISMATCH" not in codes, f"{method} {path}"
        else:
            assert "ORIGIN_MISMATCH" in codes, f"{method} {path}"


def test_routes_added_behind_a_gate_document_the_gate_errors() -> None:
    """관문을 건 경로를 더하면, 경로에 따로 적지 않아도 그 관문의 오류가 실린다."""
    with TestClient(create_gated_app()) as client:
        document = openapi_document(client)

    assert documented_errors(document, "GET", USER_ROUTE) == {
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED"},
        **INTERNAL_ERROR,
    }
    assert documented_errors(document, "GET", ADMIN_ROUTE) == {
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED", "ADMIN_ONLY"},
        **INTERNAL_ERROR,
    }


def test_each_error_schema_is_the_common_format_with_a_fixed_code(
    document: dict[str, Any],
) -> None:
    """code마다 스키마가 하나이며, code와 message가 필수인 문자열이다(API.md 2.3절).

    응답의 설명에는 code마다 언제 나가는지가 있다.
    """
    for method, path, found in operations(document):
        errors = documented_errors(document, method, path)
        for status, codes in errors.items():
            response = found["responses"][str(status)]
            schema = resolve(document, response_schema(document, response))
            for branch in schema.get("anyOf", [schema]):
                error = resolve(document, branch)
                assert {"code", "message"} <= set(error["required"]), (path, status)
                assert error["properties"]["code"]["type"] == "string", (path, status)
                assert error["properties"]["message"]["type"] == "string", (path, status)
            for code in codes:
                assert code in response["description"], (path, status, code)


def test_fastapi_default_validation_schemas_are_not_in_the_document(
    document: dict[str, Any],
) -> None:
    schemas = document["components"]["schemas"]

    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas


# --- TC-5.4.23 ----------------------------------------------------------------

BUNDLES_PATH = "/api/admin/bundles"
# 두 모양이 함께 담는 필드.
COMMON_LOAD_FIELDS = {"bundle_type", "ignored_fields", "normalized_embeddings"}


def test_bundle_load_success_is_documented_as_a_union_split_by_bundle_type(
    document: dict[str, Any],
) -> None:
    """TC-5.4.23. 적재 경로의 200은 책 묶음과 음악 묶음의 두 모양의 합이고 bundle_type으로 갈린다.

    프론트엔드가 문서에서 타입을 만든다(API.md 4.9절). book과 music이 모두 선택인 한 모양이면,
    두 필드를 함께 담거나 하나도 담지 않은 응답도 맞는 것으로 타입이 만들어진다.
    """
    schema = response_schema(
        document, operation(document, "POST", BUNDLES_PATH)["responses"]["200"]
    )

    [union_keyword] = [keyword for keyword in ("oneOf", "anyOf") if keyword in schema]
    branches = schema[union_keyword]
    assert schema["discriminator"]["propertyName"] == "bundle_type"
    mapping = schema["discriminator"]["mapping"]
    assert set(mapping) == {"book", "music"}
    assert sorted(branch["$ref"] for branch in branches) == sorted(mapping.values())

    book = resolve(document, {"$ref": mapping["book"]})
    music = resolve(document, {"$ref": mapping["music"]})
    for kind, shape, field in (("book", book, "book"), ("music", music, "music")):
        assert shape["type"] == "object", kind
        assert set(shape["properties"]) == COMMON_LOAD_FIELDS | {field}, kind
        assert set(shape["required"]) == COMMON_LOAD_FIELDS | {field}, kind
        assert shape["properties"]["bundle_type"]["const"] == kind
    assert "book" not in music["properties"]
    assert "music" not in book["properties"]

    loaded = resolve(document, music["properties"]["music"])
    assert set(loaded["properties"]) == {
        "track_count",
        "new_track_count",
        "segment_count",
        "tracks",
    }
    assert set(loaded["required"]) == set(loaded["properties"])
    for name in ("track_count", "new_track_count", "segment_count"):
        assert loaded["properties"][name]["type"] == "integer", name
    tracks = loaded["properties"]["tracks"]
    assert tracks["type"] == "array"
    item = resolve(document, tracks["items"])
    assert set(item["properties"]) == set(item["required"]) == {"id", "version_no"}
    assert item["properties"]["id"]["type"] == "string"
    assert item["properties"]["version_no"]["type"] == "integer"

    loaded_book = resolve(document, book["properties"]["book"])
    assert set(loaded_book["properties"]) == set(loaded_book["required"]) == {"id", "version_no"}


def test_no_schema_name_carries_a_module_path(document: dict[str, Any]) -> None:
    """TC-5.4.23. 문서의 스키마 이름에 모듈 경로(app__...)가 붙은 것이 없다.

    응답 형식의 이름이 다른 폴더의 것과 겹치면 FastAPI가 이름에 모듈 경로를 붙인다.
    """
    names = set(document["components"]["schemas"])

    assert {"BookBundleLoadResponse", "MusicBundleLoadResponse"} <= names
    assert [name for name in names if name.startswith("app__")] == []
