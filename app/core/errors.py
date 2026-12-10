"""모든 에러 응답을 {code, message, detail} 형식으로 바꾸고, 그 오류를 OpenAPI 문서에 싣는다.

형식은 docs/API.md 2.3절에, 문서에 싣는 방법은 docs/ADR.md의 ADR-052에 있다.

기능 코드는 정해진 에러를 ErrorKind로 두고 AppError로 던지며, 그 오류를 던지는 경로 함수나 의존성
함수에 raises로 적는다. 요청 검증 실패, HTTP 예외(없는 경로의 404와 405 포함), 처리되지 않은 예외는
여기의 처리기가 같은 형식으로 바꾼다. `detail`은 값이 있을 때에만 넣는다.
"""

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.utils import is_body_allowed_for_status_code
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

logger = logging.getLogger(__name__)

_VALIDATION_ERROR_MESSAGE = "요청 형식이 올바르지 않습니다."
_OTHER_HTTP_ERROR_MESSAGE = "요청을 처리할 수 없습니다."


@dataclass(frozen=True)
class DetailItems:
    """오류의 detail이 담는 항목의 OpenAPI 스키마. detail은 이 항목의 목록이다.

    name은 OpenAPI 문서의 components에 싣는 스키마의 이름이다.
    """

    name: str
    schema: Mapping[str, Any]


@dataclass(frozen=True)
class ErrorKind:
    """기능 코드가 직접 내는 오류 한 가지(docs/API.md 2.3절).

    응답을 만들 때와 OpenAPI 문서에 실을 때 같은 값을 쓴다. 그래서 둘이 어긋나지 않는다(ADR-052).
    when은 문서의 응답 설명에 적는, 이 오류가 언제 나가는지다. detail_items가 있는 오류는 응답에
    detail을 언제나 담고, 문서에도 그 항목의 모양을 싣는다.
    """

    status_code: int
    code: str
    message: str
    when: str
    detail_items: DetailItems | None = None

    def error(self, detail: object | None = None) -> AppError:
        """이 오류로 응답하게 하는 예외. 경로 함수와 의존성, service가 던진다."""
        return AppError(self.status_code, self.code, self.message, detail)

    def response(self) -> JSONResponse:
        """이 오류의 응답. 예외 처리기 안이나 처리기 바깥의 미들웨어에서 직접 응답할 때 쓴다."""
        return error_response(self.status_code, self.code, self.message)


INTERNAL_ERROR = ErrorKind(
    500,
    "INTERNAL_ERROR",
    "서버에서 예상하지 못한 문제가 생겼습니다.",
    when="서버 내부에서 예상하지 못한 문제가 생겼을 때",
)
# 관문(app/core/gate.py)이 내는 401. 상태만으로 code가 정해지는 HTTP 예외 401도 이 값을 쓴다.
NOT_AUTHENTICATED = ErrorKind(
    401,
    "NOT_AUTHENTICATED",
    "로그인이 필요합니다.",
    when="로그인하지 않았거나 로그인 상태가 만료됐을 때",
)
# 주소가 가리키는 대상(책, 버전, 챕터 등)이 없을 때 기능 코드가 내는 404(ADR-054). 없는 경로의 404도
# 이 값을 쓴다. 프론트엔드가 두 404를 같은 모양으로 받아야 하기 때문이다.
NOT_FOUND = ErrorKind(
    404,
    "NOT_FOUND",
    "요청한 대상을 찾을 수 없습니다.",
    when="요청한 대상이 없을 때",
)
# 백엔드가 바깥 서비스에 닿지 못했거나 그 서비스가 오류를 응답했을 때 기능 코드가 내는 502.
# 공통 층의 오류이므로 문구에 서비스의 이름을 적지 않는다. message는 실패의 원인이나 바깥 서비스가
# 준 값을 담지 않는 고정된 문장이다. 상태만으로 code가 정해지는 HTTP 예외 502도 이 값을 쓴다
# (ADR-052, API.md 2.3절).
BAD_GATEWAY = ErrorKind(
    502,
    "BAD_GATEWAY",
    "바깥 서비스와 통신하지 못했습니다. 잠시 뒤에 다시 시도해 주세요.",
    when="백엔드가 바깥 서비스에 닿지 못했거나 그 서비스가 오류를 응답했을 때",
)

# docs/API.md 2.3절의 표에서 상태만으로 code가 하나로 정해지는 HTTP 예외의 code와 message.
# 403은 NOT_ALLOWED, ADMIN_ONLY, ORIGIN_MISMATCH 여럿이라서 상태만으로 고를 수 없다. 그 오류를 내는
# 곳이 ErrorKind로 낸다. 표에 없는 상태는 HTTPStatus의 이름을 code로 쓴다(예: 409 → CONFLICT).
# 400은 FastAPI가 본문을 해석하지 못할 때(UTF-8이 아닌 바이트, 깨진 multipart) 스스로 던진다.
_HTTP_ERRORS: dict[int, tuple[str, str]] = {
    400: ("VALIDATION_ERROR", _VALIDATION_ERROR_MESSAGE),
    401: (NOT_AUTHENTICATED.code, NOT_AUTHENTICATED.message),
    404: (NOT_FOUND.code, NOT_FOUND.message),
    405: ("METHOD_NOT_ALLOWED", "이 경로에서는 쓸 수 없는 메서드입니다."),
    500: (INTERNAL_ERROR.code, INTERNAL_ERROR.message),
    502: (BAD_GATEWAY.code, BAD_GATEWAY.message),
}

# OpenAPI 문서에 싣는 검증 실패 응답(400)의 스키마. 실제 응답과 같은 모양이다.
# detail은 요청 검증 실패에만 있다. 본문을 해석하지 못한 HTTP 예외 400에는 없으므로 필수로
# 적지 않는다.
_VALIDATION_ERROR_SCHEMA = "ValidationErrorResponse"
_VALIDATION_ERROR_DETAIL_SCHEMA = "ValidationErrorDetail"
_SCHEMA_REF = "#/components/schemas/"
_OPENAPI_SCHEMAS: dict[str, dict[str, Any]] = {
    _VALIDATION_ERROR_DETAIL_SCHEMA: {
        "title": _VALIDATION_ERROR_DETAIL_SCHEMA,
        "type": "object",
        "properties": {
            "field": {"title": "Field", "type": "string"},
            "reason": {"title": "Reason", "type": "string"},
        },
        "required": ["field", "reason"],
    },
    _VALIDATION_ERROR_SCHEMA: {
        "title": _VALIDATION_ERROR_SCHEMA,
        "type": "object",
        "properties": {
            "code": {"title": "Code", "type": "string", "const": "VALIDATION_ERROR"},
            "message": {"title": "Message", "type": "string"},
            "detail": {
                "title": "Detail",
                "type": "array",
                "items": {"$ref": _SCHEMA_REF + _VALIDATION_ERROR_DETAIL_SCHEMA},
            },
        },
        "required": ["code", "message"],
    },
}
# FastAPI가 기본으로 싣는 검증 실패(422)의 스키마. 이 서버는 그 형식으로 응답하지 않는다.
_FASTAPI_VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")

# 요청 검증 오류의 위치(loc)에서 첫 요소로 오는 값. 필드 이름에는 넣지 않는다.
_REQUEST_LOCATIONS = frozenset({"body", "query", "path", "header", "cookie"})


class AppError(Exception):
    """기능 코드가 정해진 에러 응답을 내보낼 때 던지는 예외. 값이 응답에 그대로 나간다."""

    def __init__(
        self, status_code: int, code: str, message: str, detail: object | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.detail = detail


@dataclass(frozen=True)
class FieldProblem:
    """범위를 벗어난 요청 필드 하나. 검증 오류의 detail 항목 하나가 된다(API.md 2.3절)."""

    field: str  # 어긋난 요청 필드의 이름. 예: "first_sentence_idx"
    reason: str  # 사람이 읽는 이유


def range_validation_error(*problems: FieldProblem) -> AppError:
    """본문의 값이 형식에는 맞지만 범위를 벗어났을 때의 400 VALIDATION_ERROR를 만든다.

    만들어 돌려주기만 하고 던지지 않는다. 부르는 쪽이 `raise range_validation_error(...)`로 쓴다.
    응답은 형식 검사의 실패(_handle_validation_error)와 같은 status, code, message이고, detail은
    받은 순서대로의 {field, reason} 목록이다(API.md 2.3절). 필드의 이름이나 범위의 규칙은 이 함수가
    알지 않는다. 범위 위반의 400을 만드는 함수는 이것 하나다(E6 S6.2).

    이 오류를 위한 ErrorKind는 두지 않고 raises로 적지도 않는다. 문서의 400은 본문을 받는 경로에
    이미 실린다(app/core/json_body.py). 같은 상태 코드를 raises로 또 적으면 문서를 만드는 코드가
    실패한다(_add_documented_errors).
    """
    if not problems:
        raise ValueError("범위 위반의 오류에는 어긋난 필드가 하나 이상 있어야 한다.")
    detail = [{"field": problem.field, "reason": problem.reason} for problem in problems]
    return AppError(400, "VALIDATION_ERROR", _VALIDATION_ERROR_MESSAGE, detail)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    # FastAPI의 HTTPException은 Starlette의 것을 물려받는다.
    # 없는 경로의 404와 405는 Starlette가 낸다.
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    # Exception에 건 처리기는 Starlette가 가장 바깥의 ServerErrorMiddleware에서 부른다.
    app.add_exception_handler(Exception, _handle_unhandled_exception)
    # 처리되지 않은 예외는 어느 경로에서든 날 수 있으므로 모든 경로의 문서에 싣는다.
    document_app_errors(app, INTERNAL_ERROR)
    # 위 처리기는 검증 실패를 422가 아니라 400으로 바꾼다. OpenAPI 문서도 그에 맞추고, 경로가 내는
    # 오류를 모두 싣는다. 프론트엔드가 이 문서에서 타입을 만들기 때문이다(docs/API.md 1절, ADR-052).
    app.openapi = _openapi_with_error_format(app, app.openapi)


# raises가 함수에 붙여 두는 속성의 이름.
_RAISES_ATTRIBUTE = "_documented_errors"
# document_app_errors가 앱에 붙여 두는 속성의 이름.
_APP_ERRORS_ATTRIBUTE = "documented_app_errors"

MethodFilter = Callable[[str], bool]


def raises[F: Callable[..., Any]](*errors: ErrorKind) -> Callable[[F], F]:
    """경로 함수나 의존성 함수가 직접 내는 오류를 그 함수에 적어 둔다(ADR-052).

    OpenAPI 문서를 만들 때, 경로마다 그 경로 함수와 경로가 거치는 의존성에 적힌 오류를 모아 싣는다.
    그래서 관문 같은 의존성에 한 번 적으면 그것을 거는 모든 경로에 실린다. service가 던지는 오류는
    그 service를 부르는 경로 함수에 적는다. 함수 자체는 바꾸지 않고 그대로 돌려준다.
    """

    def mark(function: F) -> F:
        setattr(function, _RAISES_ATTRIBUTE, (*_raised_by(function), *errors))
        return function

    return mark


def document_app_errors(
    app: FastAPI, *errors: ErrorKind, applies_to: MethodFilter | None = None
) -> None:
    """경로 밖(예외 처리기, 미들웨어)에서 앱 전체에 걸리는 오류를 OpenAPI 문서에 싣게 한다(ADR-052).

    applies_to가 있으면 그 함수가 참을 돌려주는 메서드(대문자)의 경로에만 싣는다.
    """
    registered: list[tuple[ErrorKind, MethodFilter | None]] = getattr(
        app.state, _APP_ERRORS_ATTRIBUTE, []
    )
    added = [(error, applies_to) for error in errors]
    setattr(app.state, _APP_ERRORS_ATTRIBUTE, [*registered, *added])


def validation_error_openapi_response() -> dict[str, Any]:
    """OpenAPI 문서에 싣는 검증 실패(400)의 응답. 실제 응답과 같은 공통 에러 형식이다.

    FastAPI가 검증하지 않는 본문을 경로 함수에서 직접 읽고 RequestValidationError를 던지는 경로는,
    이것을 그 경로의 responses에 400으로 싣는다. 스키마는 아래의 문서 고치기가 components에 넣는다.
    """
    return {
        "description": "- `VALIDATION_ERROR`: 요청의 형식이나 값이 잘못됐을 때",
        "content": {
            "application/json": {"schema": {"$ref": _SCHEMA_REF + _VALIDATION_ERROR_SCHEMA}}
        },
    }


def _openapi_with_error_format(
    app: FastAPI, generate: Callable[[], dict[str, Any]]
) -> Callable[[], dict[str, Any]]:
    """FastAPI가 만든 OpenAPI 문서를 이 서버의 실제 오류 응답에 맞춘다.

    두 단계로 고친다. 먼저 FastAPI의 검증 실패 422를 공통 에러 형식의 400으로 바꾸고, 다음에 경로가
    낼 수 있는 오류(_add_documented_errors)를 싣는다. 순서를 지킨다. 뒤 단계가 싣는 422
    (BUNDLE_INVALID 같은)를 앞 단계가 지우지 않게 하기 위해서다. FastAPI는 문서를 한 번 만들어 두고
    같은 객체를 돌려주므로, 여러 번 고쳐도 결과가 같게 쓴다.
    """

    def openapi() -> dict[str, Any]:
        document = generate()
        _replace_fastapi_validation_responses(document)
        _add_documented_errors(app, document)
        return document

    return openapi


def _replace_fastapi_validation_responses(document: dict[str, Any]) -> None:
    """FastAPI가 실은 검증 실패의 422를 공통 에러 형식의 400으로 바꾼다.

    검증이 실패할 수 없는 경로(_validation_cannot_fail)에서는 422를 400으로 바꾸지 않고 지우기만
    한다(ADR-057). 경로가 responses에 직접 실은 400은 어느 경우에도 건드리지 않는다.

    두 가지를 따로 정한다. 422를 하나라도 지웠으면 그것이 가리키던 FastAPI의 스키마를 지운다. 공통
    형식의 400을 가리키는 경로(바꾼 경로나 400을 직접 실은 경로)가 하나라도 있으면 그 스키마를
    components에 넣는다. 경로가 400에 다른 모델을 실었거나 검증이 실패할 수 없는 경로뿐이면 공통
    형식의 400은 들어가지 않으므로, 둘 가운데 하나만 일어날 수 있다. 지우는 422는 FastAPI의 스키마를
    가리키는 것뿐이다.
    """
    removed_422 = False
    refers_to_error_format = False
    for operations in document.get("paths", {}).values():
        for operation in operations.values():
            responses = operation.get("responses", {})
            if _refers_to(responses.get("422"), _FASTAPI_VALIDATION_SCHEMAS[0]):
                del responses["422"]
                if not _validation_cannot_fail(operation):
                    responses.setdefault("400", validation_error_openapi_response())
                removed_422 = True
            if _refers_to(responses.get("400"), _VALIDATION_ERROR_SCHEMA):
                refers_to_error_format = True
    if removed_422 or refers_to_error_format:
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        if removed_422:
            for name in _FASTAPI_VALIDATION_SCHEMAS:
                schemas.pop(name, None)
        if refers_to_error_format:
            schemas.update(_OPENAPI_SCHEMAS)


def _validation_cannot_fail(operation: Mapping[str, Any]) -> bool:
    """문서의 operation 하나가 요청 검증에 실패할 수 없는지(ADR-057).

    요청 본문이 없고 매개변수가 모두 제약 없는 문자열 경로 매개변수이면, 어떤 요청이든 검증을
    통과한다. 경로의 이름이 아니라 문서에 실린 매개변수의 모양으로 판단하므로, 그 경로에 다른
    매개변수나 본문이 더해지면 저절로 거짓이 된다. 문서에 싣지 않는 매개변수(include_in_schema가
    거짓인 것)는 보지 못한다.
    """
    if "requestBody" in operation:
        return False
    parameters: list[Mapping[str, Any]] = operation.get("parameters", [])
    return all(_is_unconstrained_string_path(parameter) for parameter in parameters)


# 값을 제한하지 않는 스키마의 키. 이 밖의 키(길이, 패턴, enum, format, $ref, anyOf 등)가 하나라도
# 있으면 제약이 있는 것으로 본다. 모르는 키를 제약으로 보아야, 실패할 수 있는 경로의 400을 빼지
# 않는다.
_UNCONSTRAINED_STRING_KEYS = frozenset({"type", "title", "description", "examples"})


def _is_unconstrained_string_path(parameter: Mapping[str, Any]) -> bool:
    if parameter.get("in") != "path" or not isinstance(parameter.get("schema"), dict):
        return False
    schema = cast(dict[str, Any], parameter["schema"])
    return schema.get("type") == "string" and set(schema) <= _UNCONSTRAINED_STRING_KEYS


def _refers_to(response: object, schema_name: str) -> bool:
    if not isinstance(response, dict):
        return False
    content = cast(dict[str, Any], response).get("content", {})
    schema = content.get("application/json", {}).get("schema", {})
    return schema.get("$ref") == _SCHEMA_REF + schema_name


def _add_documented_errors(app: FastAPI, document: dict[str, Any]) -> None:
    """경로마다 그 경로가 낼 수 있는 오류를 상태 코드별 응답으로 싣는다(ADR-052).

    경로의 오류는 경로 함수와 그 경로가 거치는 의존성에 raises로 적힌 것, 그리고
    document_app_errors로 앱에 등록된 것 가운데 그 메서드에 걸리는 것이다. 이미 있는 응답과 상태
    코드가 겹치는데 내용이 다르면 실패한다. 조용히 덮거나 건너뛰면 문서가 실제 응답과 어긋난다.
    """
    app_errors: list[tuple[ErrorKind, MethodFilter | None]] = getattr(
        app.state, _APP_ERRORS_ATTRIBUTE, []
    )
    paths: dict[str, dict[str, Any]] = document.get("paths", {})
    schemas: dict[str, Mapping[str, Any]] = {}
    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute) or not route.include_in_schema:
            continue
        raised = _raised_on(route.dependant)
        for method in sorted(route.methods or ()):
            operation = paths.get(route.path_format or "", {}).get(method.lower())
            if operation is None:
                continue
            applied = [error for error, applies in app_errors if applies is None or applies(method)]
            responses: dict[str, Any] = operation.setdefault("responses", {})
            for status, group in _by_status([*raised, *applied]).items():
                response = _error_openapi_response(group)
                existing = responses.get(str(status))
                if existing is not None and existing != response:
                    raise RuntimeError(
                        f"{method} {route.path_format}의 문서에 {status} 응답이 이미 있다. "
                        "기능 코드가 내는 오류는 raises로만 적고, responses에는 본문을 직접 "
                        "검증하는 경로의 400(validation_error_openapi_response)만 싣는다"
                        "(ARCHITECTURE.md 8절, ADR-052)."
                    )
                responses[str(status)] = response
                for error in group:
                    _merge_schemas(schemas, _error_schemas(error))
            ordered = sorted(responses.items(), key=lambda item: (not item[0].isdigit(), item[0]))
            responses.clear()
            responses.update(ordered)
    if schemas:
        _merge_schemas(document.setdefault("components", {}).setdefault("schemas", {}), schemas)


def _merge_schemas(into: dict[str, Any], schemas: Mapping[str, Mapping[str, Any]]) -> None:
    """스키마를 이름으로 더한다. 같은 이름에 다른 스키마가 이미 있으면 덮지 않고 실패한다.

    오류의 스키마 이름은 code와 DetailItems의 이름에서 나온다. 그래서 경로가 달라도 같은 code를 다른
    detail로 정의하면 이름이 겹친다. 뒤의 것으로 덮으면 앞 경로의 문서가 실제 응답과 어긋난다.
    """
    for name, schema in schemas.items():
        if name in into and into[name] != schema:
            raise RuntimeError(
                f"OpenAPI 문서에 같은 이름의 다른 스키마가 있다: {name}. 같은 code는 앱 전체에서 "
                "ErrorKind 하나로 정의한다(ADR-052)."
            )
        into[name] = schema


def _raised_by(function: object) -> tuple[ErrorKind, ...]:
    return getattr(function, _RAISES_ATTRIBUTE, ())


def _raised_on(dependant: Dependant) -> list[ErrorKind]:
    """경로 함수와 그 경로가 거치는 모든 의존성(의존성의 의존성 포함)에 raises로 적힌 오류."""
    found = list(_raised_by(dependant.call))
    for sub_dependant in dependant.dependencies:
        found.extend(_raised_on(sub_dependant))
    return found


def _by_status(errors: Iterable[ErrorKind]) -> dict[int, list[ErrorKind]]:
    """오류를 상태 코드마다 모은다. 같은 code는 한 번만 둔다.

    같은 code가 다르게 정의됐으면 실패한다.
    """
    unique: dict[str, ErrorKind] = {}
    for error in errors:
        known = unique.setdefault(error.code, error)
        if known != error:
            raise RuntimeError(f"code가 같은데 다르게 정의된 오류가 있다: {error.code}")
    grouped: dict[int, list[ErrorKind]] = {}
    for error in unique.values():
        grouped.setdefault(error.status_code, []).append(error)
    return dict(sorted(grouped.items()))


def _schema_name(code: str) -> str:
    """code의 스키마 이름. VALIDATION_ERROR의 스키마(ValidationErrorResponse)와 같은 규칙이다."""
    return "".join(part.capitalize() for part in code.split("_")) + "Response"


def _error_openapi_response(errors: Sequence[ErrorKind]) -> dict[str, Any]:
    """상태 코드 하나의 응답. code가 여럿이면 그 스키마들을 anyOf로 묶는다."""
    refs = [{"$ref": _SCHEMA_REF + _schema_name(error.code)} for error in errors]
    schema = refs[0] if len(refs) == 1 else {"anyOf": refs}
    description = "\n".join(f"- `{error.code}`: {error.when}" for error in errors)
    return {"description": description, "content": {"application/json": {"schema": schema}}}


def _error_schemas(error: ErrorKind) -> dict[str, Mapping[str, Any]]:
    """오류 하나가 components에 싣는 스키마. code는 그 값 하나로 고정한다(API.md 2.3절)."""
    name = _schema_name(error.code)
    properties: dict[str, Any] = {
        "code": {"title": "Code", "type": "string", "const": error.code},
        "message": {"title": "Message", "type": "string"},
    }
    required = ["code", "message"]
    found: dict[str, Mapping[str, Any]] = {}
    if error.detail_items is not None:
        properties["detail"] = {
            "title": "Detail",
            "type": "array",
            "items": {"$ref": _SCHEMA_REF + error.detail_items.name},
        }
        required.append("detail")
        found[error.detail_items.name] = error.detail_items.schema
    found[name] = {"title": name, "type": "object", "properties": properties, "required": required}
    return found


def error_response(
    status_code: int,
    code: str,
    message: str,
    detail: object | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """API.md 2.3절의 형식으로 에러 응답을 만든다.

    예외 처리기 바깥에서 도는 미들웨어(app/core/origin.py)도 이 함수로 만든 응답
    (ErrorKind.response)을 보낸다. 미들웨어가 AppError를 던지면 처리기를 만나지 못하고 500이 되기
    때문이다.
    """
    content: dict[str, object] = {"code": code, "message": message}
    if detail is not None:
        content["detail"] = jsonable_encoder(detail)
    return JSONResponse(status_code=status_code, content=content, headers=headers)


# 처리기는 Starlette의 형식대로 (Request, Exception)을 받는다. 각 처리기는 등록한 예외에만 불리므로
# cast로 그 타입을 알린다.


async def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    error = cast(AppError, exc)
    return error_response(error.status_code, error.code, error.message, error.detail)


async def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    errors = cast(RequestValidationError, exc).errors()
    detail = [{"field": _field_of(error), "reason": str(error["msg"])} for error in errors]
    return error_response(400, "VALIDATION_ERROR", _VALIDATION_ERROR_MESSAGE, detail)


def _field_of(error: Mapping[str, Any]) -> str:
    # 깨진 JSON의 위치(loc)에는 필드 이름이 아니라 글자 번호가 든다("body", 22). 가리킬 필드가
    # 없으므로 본문 전체가 틀린 경우와 같이 빈 문자열을 쓴다(API.md 2.3절).
    if error["type"] == "json_invalid":
        return ""
    return _field_name(error["loc"])


def _field_name(loc: Sequence[object]) -> str:
    """("body", "item", "price")를 "item.price"로 바꾼다. 목록의 순번도 한 마디로 잇는다."""
    parts = list(loc)
    if parts and parts[0] in _REQUEST_LOCATIONS:
        parts = parts[1:]
    return ".".join(str(part) for part in parts)


async def _handle_http_exception(request: Request, exc: Exception) -> Response:
    error = cast(StarletteHTTPException, exc)
    status_code = error.status_code
    # 204, 205, 304와 1xx의 응답에는 본문이 있으면 안 된다. 본문을 붙이면 서버가 응답을 끊는다.
    if not is_body_allowed_for_status_code(status_code):
        return Response(status_code=status_code, headers=error.headers)
    if status_code in _HTTP_ERRORS:
        code, message = _HTTP_ERRORS[status_code]
    else:
        try:
            code, message = HTTPStatus(status_code).name, _OTHER_HTTP_ERROR_MESSAGE
        except ValueError:
            # 499처럼 HTTP 표준에 이름이 없는 상태는 code를 정할 수 없다. 던진 코드의 잘못이므로
            # 예상하지 못한 문제로 응답하고, 무엇을 던졌는지 로그에 남긴다.
            _log_server_error("이름이 없는 HTTP 상태의 예외", request, error)
            return INTERNAL_ERROR.response()
    if status_code >= 500:
        # 응답만으로는 처리되지 않은 예외와 구별되지 않으므로, 원인을 서버 로그에 남긴다.
        _log_server_error("서버 오류로 응답한 HTTP 예외", request, error)
    # 예외의 detail은 응답에 담지 않는다. 영어 원문("Not Found")이거나
    # 던진 쪽의 내부 사정일 수 있다. 405의 Allow처럼 예외가 함께 실은 헤더는 그대로 보낸다.
    return error_response(status_code, code, message, headers=error.headers)


def _log_server_error(what: str, request: Request, error: StarletteHTTPException) -> None:
    # 예외의 detail은 응답에 담지 않으므로 로그에만 남긴다. exc_info로 던진 자리의 스택과
    # 원인 예외(raise ... from)도 함께 남는다.
    logger.error(
        "%s: %s %s → %s (%s)",
        what,
        request.method,
        request.url.path,
        error.status_code,
        error.detail,
        exc_info=error,
    )


async def _handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    # 응답에는 예외의 메시지, 타입, 스택을 넣지 않는다. 저작권이 있는 본문이나
    # 데이터베이스 주소 같은 내부 정보가 새면 안 되기 때문이다(docs/ARCHITECTURE.md 1절).
    # 예외는 서버 로그에만 스택과 함께 남긴다.
    logger.exception("처리되지 않은 예외: %s %s", request.method, request.url.path, exc_info=exc)
    return INTERNAL_ERROR.response()
