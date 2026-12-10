"""JSON 본문을 관문 뒤에 읽어 검증하는 의존성(ADR-076)."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import FastAPI, Request
from pydantic import BaseModel


def json_body[M: BaseModel](model: type[M]) -> Callable[[Request], Coroutine[Any, Any, M]]:
    raise NotImplementedError


def json_body_openapi(model: type[BaseModel]) -> dict[str, Any]:
    raise NotImplementedError


def document_json_bodies(app: FastAPI) -> None:
    raise NotImplementedError
