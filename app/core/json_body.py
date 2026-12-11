"""JSON 본문을 관문 뒤에 읽어 검증하는 의존성과, 그 본문을 OpenAPI 문서에 싣는 함수(ADR-076).

관문과 출처 확인은 본문을 검사하기 전에 끝나야 한다. 로그인하지 않은 요청에는 본문이 어떻든 401이
나가야 하기 때문이다(E6의 "못 박을 것", API.md 2.2절). 그런데 경로 함수가 Pydantic 모델을 본문
매개변수로 받으면, FastAPI는 의존성(관문)을 풀기 전에 본문을 JSON으로 해석한다. 그래서 로그인하지
않은 요청이 깨진 JSON을 보내면 401이 아니라 400이 나간다. 이 모듈은 본문을 의존성으로 읽어, 라우터의
dependencies로 건 관문을 지난 뒤에 검증하게 한다.

경로는 이렇게 쓴다. **본문을 경로 함수의 매개변수로 선언하지 않는다**(Pydantic 모델, Body,
Form 모두).

    @router.put("/{book_id}/last-position", status_code=204,
                openapi_extra=json_body_openapi(LastPositionRequest))
    async def save(book_id: str,
                   body: Annotated[LastPositionRequest, Depends(json_body(LastPositionRequest))]
                   ) -> None: ...

- json_body가 만든 의존성은 Request 하나만 받는다. 본문을 읽어 JSON으로 해석하고 형식 클래스로
  검증한다. JSON으로 해석되지 않는 본문(깨진 JSON, 빈 본문, UTF-8이 아닌 바이트, 해석기가 감당하지
  못하는 본문)과 형식에 맞지 않는 본문은 FastAPI의 검증 실패와 같은 RequestValidationError로
  올린다. 응답은 app/core/errors.py의 처리기 하나가 만들므로, FastAPI의 형식 검사가 내는 400과 같은
  모양이다(API.md 2.3절). 이 모듈은 응답을 직접 만들지 않는다.
- Content-Type 헤더를 보지 않는다. 다른 사이트에서 온 상태를 바꾸는 요청은 출처 확인이 관문보다도
  먼저 거절한다(API.md 2.4절).
- 본문이나 받은 값을 로그에 남기지 않는다. 오류 항목에도 받은 값(input)을 담지 않는다.
- 형식 클래스는 다른 모델을 품지 않은 평평한 형식만 받는다(model_json_schema()에 $defs가 없는
  형식). 이번에 받는 본문은 정수 필드만 있는 형식이며, 쓰이지 않는 중첩의 처리를 검증하지 않은 채
  두지 않기 위해서다. 그런 형식은 json_body와 json_body_openapi를 부르는 때에 ValueError다.
- 본문을 매개변수로 받지 않으므로 FastAPI는 요청 본문을 문서에 싣지 않는다. json_body_openapi가
  요청 본문과 400을 openapi_extra로 싣고, create_app()이 부르는 document_json_bodies가 형식 클래스의
  스키마를 components에 그 이름으로 싣는다. 프론트엔드가 이 문서에서 타입을 만든다(API.md 1절).
"""

import json
from collections.abc import Callable, Coroutine
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel, ValidationError

from app.core.errors import validation_error_openapi_response

# json_body가 만든 의존성에 형식 클래스를 붙여 두는 속성의 이름. document_json_bodies가 경로의
# 의존성을 따라가며 이 속성으로 형식 클래스를 찾는다. 모듈 수준의 등록표에 모으지 않는다. 앱이
# 여럿인 테스트에서 한 앱의 형식이 다른 앱의 문서에 들어가기 때문이다.
_MODEL_ATTRIBUTE = "_json_body_model"
_SCHEMA_REF = "#/components/schemas/"
# JSON으로 해석되지 않는 본문의 이유. FastAPI가 깨진 JSON에 쓰는 문구와 같다(API.md 2.3절의 예).
_JSON_INVALID_MESSAGE = "JSON decode error"


def json_body[M: BaseModel](model: type[M]) -> Callable[[Request], Coroutine[Any, Any, M]]:
    """요청의 JSON 본문을 model로 검증해 돌려주는 FastAPI의 의존성을 만든다.

    경로 함수에서 `Annotated[M, Depends(json_body(M))]`로 받는다. 라우터의 dependencies로 건 관문은
    이 의존성보다 먼저 풀린다. 다른 모델을 품은 형식은 ValueError다.
    """
    _refuse_nested(model)

    async def read_json_body(request: Request) -> M:
        raw = await request.body()
        try:
            value = json.loads(raw)
        except ValueError, RecursionError:
            # ValueError는 깨진 JSON과 빈 본문(JSONDecodeError), UTF-8이 아닌 바이트
            # (UnicodeDecodeError), int(str)가 읽지 못하는 긴 정수다. RecursionError는 해석기가
            # 감당하지 못하게 깊이 중첩된 본문이다. 모두 JSON으로 읽지 못한 것이므로 field가 빈
            # 문자열인 검증 실패다(errors.py의 _field_of).
            raise RequestValidationError(
                [{"type": "json_invalid", "loc": ("body",), "msg": _JSON_INVALID_MESSAGE}]
            ) from None
        try:
            return model.model_validate(value)
        except ValidationError as error:
            # 본문을 매개변수로 받을 때 FastAPI가 내는 오류와 같게 위치의 맨 앞에 body를 붙인다.
            # 그래서 field가 필드의 이름이 되고, 본문 전체가 틀리면 빈 문자열이 된다.
            items = error.errors(include_url=False, include_input=False)
            raise RequestValidationError(
                [{**item, "loc": ("body", *item["loc"])} for item in items]
            ) from None

    setattr(read_json_body, _MODEL_ATTRIBUTE, model)
    return read_json_body


def json_body_openapi(model: type[BaseModel]) -> dict[str, Any]:
    """json_body로 본문을 받는 경로의 openapi_extra. 요청 본문과 검증 실패의 400을 싣는다.

    요청 본문의 스키마는 components의 형식 클래스 이름을 가리킨다. 그 스키마는
    document_json_bodies가 싣는다. 400을 함께 싣는 것은 경로 매개변수도 쿼리도 없는 경로에서 빠지지
    않게 하기 위해서다. 그런 경로에는 FastAPI가 422를 싣지 않아 errors.py가 400으로 바꿀 것이 없다.
    다른 모델을 품은 형식은 ValueError다.
    """
    _refuse_nested(model)
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": _SCHEMA_REF + model.__name__}}},
        },
        "responses": {"400": validation_error_openapi_response()},
    }


def document_json_bodies(app: FastAPI) -> None:
    """json_body로 받는 형식 클래스의 스키마를 OpenAPI 문서의 components에 싣게 한다.

    문서에 실리는 경로가 거치는 의존성(의존성의 의존성 포함) 가운데 json_body가 만든 것을 찾아,
    components.schemas[형식 클래스의 이름]에 model_json_schema()를 넣는다. 같은 이름의 다른 스키마가
    이미 있으면 덮지 않고 RuntimeError다. json_body를 쓰는 경로가 없으면 문서를 바꾸지 않는다.
    FastAPI는 문서를 한 번 만들어 같은 객체를 돌려주므로, 여러 번 불려도 결과가 같게 쓴다.
    """
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        document = generate()
        _add_json_body_schemas(app, document)
        return document

    app.openapi = openapi


def _refuse_nested(model: type[BaseModel]) -> None:
    if "$defs" in model.model_json_schema():
        raise ValueError(
            f"{model.__name__}는 다른 모델을 품은 형식이다. json_body는 평평한 형식만 받는다."
        )


def _add_json_body_schemas(app: FastAPI, document: dict[str, Any]) -> None:
    models: list[type[BaseModel]] = []
    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute) or not route.include_in_schema:
            continue
        models.extend(_models_on(route.dependant))
    if not models:
        return
    schemas: dict[str, Any] = document.setdefault("components", {}).setdefault("schemas", {})
    for model in models:
        name = model.__name__
        schema = model.model_json_schema()
        if name in schemas and schemas[name] != schema:
            raise RuntimeError(
                f"OpenAPI 문서에 같은 이름의 다른 스키마가 있다: {name}. json_body로 받는 형식의 "
                "이름은 문서의 다른 스키마와 겹치지 않게 짓는다(ADR-076)."
            )
        schemas[name] = schema


def _models_on(dependant: Dependant) -> list[type[BaseModel]]:
    """경로가 거치는 모든 의존성(의존성의 의존성 포함) 가운데 json_body가 만든 것의 형식 클래스."""
    found: list[type[BaseModel]] = []
    model = getattr(dependant.call, _MODEL_ATTRIBUTE, None)
    if model is not None:
        found.append(cast(type[BaseModel], model))
    for sub_dependant in dependant.dependencies:
        found.extend(_models_on(sub_dependant))
    return found
