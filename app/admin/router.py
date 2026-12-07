"""묶음 적재 경로(docs/API.md 4.9절, E3 S3.5).

무엇을 읽고 검사하고 저장할지는 service(app/admin/service.py)가 정한다. 경로는 관문을 통과한 요청의
본문에서 file 필드의 파일을 꺼내 크기를 확인하고, 그 바이트를 service에 넘긴 뒤 결과를 응답의
형식으로 바꾼다. 이 모듈이 지키는 것은 다음과 같다.

- 관문이 본문보다 먼저다. 관리자가 아닌 사람이 올린 본문은 읽지 않는다. FastAPI는 경로 함수의
  매개변수에 UploadFile이나 Form이 있으면 의존성(관문)을 풀기 전에 본문을 읽으므로, file을
  매개변수로 선언하지 않는다. 관리자 관문은 경로의 dependencies로 걸어 다른 의존성보다 먼저 풀고,
  본문은 경로 함수 안에서 Request로 읽는다. 출처 확인은 앱 전체의 미들웨어가 관문보다 먼저
  건다(API.md 2.4절). 본문을 매개변수로 받지 않으므로 OpenAPI 문서의 요청 본문은 openapi_extra로,
  file 필드가 없을 때의 400은 responses로 직접 적는다. 본문을 매개변수로 받았다면 FastAPI가 실었을
  것들이다. 경로가 내는 413과, service가 올리는 422는 경로 함수에 raises로 적는다(ADR-052).
  프론트엔드가 이 문서에서 타입을 만든다(API.md 1절).
- 크기의 판정 기준은 file 필드에 담긴 파일의 실제 바이트 수다. Content-Length는 보지 않으므로, 그
  헤더가 없거나(chunked) 실제보다 작게 적혀 있어도 판정이 같다. 상한과 같은 크기는 받는다. 그리고
  본문은 상한에 multipart의 경계와 헤더만큼의 여유(MULTIPART_OVERHEAD_BYTES)를 더한 만큼까지만 받고,
  넘으면 다 읽기 전에 413으로 거절한다. 상한이 없는 본문을 모두 받아 두지 않기 위해서다.
- 응답은 묶음의 종류에 따라 두 모양 가운데 하나다(app/admin/schemas.py). 경로는 service의 결과를 그
  종류의 응답 형식으로 바꾸기만 한다. 책 묶음의 응답에는 music이, 음악 묶음의 응답에는 book이 없다.
- 상태 코드를 섞지 않는다. file 필드에 파일이 없으면 400 VALIDATION_ERROR, 크기 초과는 413
  CONTENT_TOO_LARGE, 묶음 자체의 문제는 service가 올리는 422 BUNDLE_INVALID다. multipart가 아닌
  본문, 깨진 multipart, 파일이 아닌 값도 파일이 없는 것과 같다. zip이 아닌 파일은 service가 422로
  거부한다. 400의 본문은 app/core/errors.py의 검증 실패 처리기가 만든다. 같은 message와 모양이 되게
  하기 위해서다.
- 파일의 이름(filename)과 Content-Type으로 묶음의 종류를 판단하지 않는다. 판단의 근거는
  manifest.json뿐이며, 그것은 service와 검증 로직이 본다.
- 받은 바이트를 디스크에 이름을 지어 저장하지 않고 메모리에서 service로 넘긴다. multipart를 해석하는
  Starlette는 1MB가 넘는 파일을 이름 없는 임시 파일(SpooledTemporaryFile)에 담으며, 이 파일은 요청이
  끝나면 닫혀 사라진다.
- 커밋하지 않는다. 저장은 DbSession(app/core/database.py)의 트랜잭션 안에서 일어나며, 경로가
  정상으로 끝나면 커밋되고 예외가 나면 되돌려진다. 그래서 BUNDLE_INVALID나 저장 중의 예외가 나면
  아무것도 남지 않는다.
- 어댑터를 import하지 않는다. 묶음 읽기는 create_app()이 set_bundle_reader_factory로 넣어 둔 함수로
  요청마다 만든다(docs/ARCHITECTURE.md 8절). 책 저장과 음악 저장은 app/books/repository.py와
  app/music/repository.py의 의존성 함수로 받고(ADR-033, ADR-048, ADR-066), 음원 저장소는
  app/core/storage.py의 get_object_storage로 받는다. 테스트는 app.dependency_overrides로 이것들을
  가짜로 바꾼다.
- 설정은 요청을 받았을 때 읽는다. create_app()과 모듈의 import는 설정을 읽지
  않는다(tests/test_main.py).
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Message, Receive

from app.admin.schemas import (
    BookBundleLoadResponse,
    BundleLoadResponse,
    MusicBundleLoadResponse,
)
from app.admin.service import BUNDLE_INVALID, BundleLoadResult, BundleService, MusicLoadResult
from app.books.repository import BooksRepository, get_books_repository
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorKind, raises, validation_error_openapi_response
from app.core.gate import require_admin
from app.core.ports import BundleReader, ObjectStorage
from app.core.storage import get_object_storage
from app.music.repository import MusicRepository, get_music_repository

router = APIRouter(prefix="/api/admin", tags=["admin"])

# 묶음 파일을 담는 multipart/form-data의 필드(API.md 4.9절).
FILE_FIELD = "file"
# 설정값의 1MB는 1024×1024바이트다(docs/CONFIGURATION.md 3.6절).
BYTES_PER_MB = 1024 * 1024
# 본문에서 파일 말고 차지하는 multipart의 경계, 부분의 헤더(파일 이름 포함)에 두는 여유. 본문이
# 상한에 이 값을 더한 것보다 크면 파일도 상한보다 클 것으로 보고 다 읽기 전에 거절한다.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

# 413은 API.md 2.3절의 표에 없으므로 HTTP 상태의 영문 이름을 code로 쓴다(ADR-044).
CONTENT_TOO_LARGE = ErrorKind(
    413,
    "CONTENT_TOO_LARGE",
    "묶음이 너무 큽니다.",
    when="올린 파일이 BUNDLE_MAX_SIZE_MB보다 클 때",
)
_MISSING_FILE_REASON = "multipart/form-data의 file 필드에 묶음 파일을 담아야 합니다."
# 본문의 multipart를 해석하지 못하면 Starlette가 던지는 HTTP 예외의 상태.
_UNPARSABLE_FORM_STATUS = 400

BundleReaderFactory = Callable[[Settings], BundleReader]
_BUNDLE_READER_FACTORY = "bundle_reader_factory"


def set_bundle_reader_factory(app: FastAPI, factory: BundleReaderFactory) -> None:
    """그 앱의 적재 경로가 쓸 묶음 읽기를 만드는 함수를 넣어 둔다. create_app()이 부른다.

    묶음 읽기 자체가 아니라 만드는 함수를 넣는 이유는, create_app()과 앱의 시작이 설정을 읽지 않아야
    하기 때문이다(tests/test_main.py). 설정은 요청을 받았을 때 읽는다.
    """
    setattr(app.state, _BUNDLE_READER_FACTORY, factory)


def get_bundle_reader(request: Request) -> BundleReader:
    """요청을 받은 앱의 묶음 읽기. 이 요청에서 읽은 설정으로 만든다. FastAPI 의존성이다.

    조립되지 않은 앱이면 바로 실패한다. 조용히 다른 것을 쓰면 무엇으로 읽었는지 알 수 없기 때문이다.
    """
    factory: BundleReaderFactory | None = getattr(request.app.state, _BUNDLE_READER_FACTORY, None)
    if factory is None:
        raise RuntimeError(
            "적재 경로가 묶음을 읽을 것이 없다. "
            "create_app()처럼 set_bundle_reader_factory를 불러라."
        )
    return factory(get_settings())


def get_bundle_service(
    reader: Annotated[BundleReader, Depends(get_bundle_reader)],
    store: Annotated[BooksRepository, Depends(get_books_repository)],
    music_store: Annotated[MusicRepository, Depends(get_music_repository)],
    object_storage: Annotated[ObjectStorage, Depends(get_object_storage)],
) -> BundleService:
    """적재 service. FastAPI 의존성이다.

    요청의 묶음 읽기, 책 저장소, 음악 저장소, 앱의 음원 저장소와, 이 요청에서 읽은
    BOOK_BUNDLE_SCHEMA_VERSION_NO와 MUSIC_BUNDLE_SCHEMA_VERSION_NO로 만든다. 두 저장소의 세션은
    요청의 세션 하나이며, 첫 질의를 보낼 때 데이터베이스에 접속한다(get_db_session). 음원 저장소는
    만들 때 네트워크에 닿지 않는다(app/core/storage.py).
    """
    settings = get_settings()
    return BundleService(
        reader=reader,
        store=store,
        book_schema_version_no=settings.book_bundle_schema_version_no,
        music_store=music_store,
        object_storage=object_storage,
        music_schema_version_no=settings.music_bundle_schema_version_no,
    )


BundleServiceDependency = Annotated[BundleService, Depends(get_bundle_service)]

# OpenAPI 문서에 싣는 요청 본문. FastAPI가 UploadFile 매개변수에 싣는 것과 같은 뜻으로, multipart의
# file 필드 하나에 바이너리를 담는다. OpenAPI 3.1의 표기(contentMediaType)와 3.0의 표기(format)를
# 함께 적어, 타입을 만드는 도구가 어느 쪽을 읽든 파일로 알아보게 한다.
_REQUEST_BODY: dict[str, Any] = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "properties": {
                    FILE_FIELD: {
                        "type": "string",
                        "format": "binary",
                        "contentMediaType": "application/octet-stream",
                        "description": "산출물 묶음의 zip 파일",
                    }
                },
                "required": [FILE_FIELD],
            }
        }
    },
}


@router.post(
    "/bundles",
    dependencies=[Depends(require_admin)],
    openapi_extra={"requestBody": _REQUEST_BODY},
    responses={400: validation_error_openapi_response()},
)
@raises(CONTENT_TOO_LARGE, BUNDLE_INVALID)
async def load_bundle(request: Request, service: BundleServiceDependency) -> BundleLoadResponse:
    """관리자가 올린 묶음을 검증하고 적재한다. 결과는 검증과 저장을 모두 마친 뒤에 응답한다.

    여기에 닿은 요청은 출처 확인과 관리자 관문을 통과한 것이다.
    """
    max_bytes = get_settings().bundle_max_size_mb * BYTES_PER_MB
    data = await _read_file(request, max_body_bytes=max_bytes + MULTIPART_OVERHEAD_BYTES)
    if len(data) > max_bytes:
        raise _too_large()
    return _response(await service.load(data))


async def _read_file(request: Request, *, max_body_bytes: int) -> bytes:
    """본문의 file 필드에 담긴 파일의 바이트.

    본문은 max_body_bytes까지만 받고, 넘으면 413을 올린다. file 필드에 파일이 없으면 400을 올린다.
    """
    limited = Request(request.scope, _limited_receive(request.receive, max_body_bytes))
    try:
        # 해석한 form이 담은 임시 파일은 블록을 나갈 때 닫는다.
        async with limited.form() as form:
            upload = form.get(FILE_FIELD)
            if not isinstance(upload, UploadFile):
                raise _missing_file()
            return await upload.read()
    except StarletteHTTPException as error:
        if error.status_code != _UNPARSABLE_FORM_STATUS:
            raise
        raise _missing_file() from error


def _limited_receive(receive: Receive, max_bytes: int) -> Receive:
    """본문을 max_bytes까지만 넘겨주는 receive. 넘으면 다음 조각을 넘기지 않고 413을 올린다.

    Starlette의 multipart 해석은 이 예외를 만나면 만들어 둔 임시 파일을 닫고 예외를 그대로 올린다.
    """
    received = 0

    async def limited() -> Message:
        nonlocal received
        message = await receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > max_bytes:
                raise _too_large()
        return message

    return limited


def _too_large() -> AppError:
    return CONTENT_TOO_LARGE.error()


def _missing_file() -> RequestValidationError:
    """file 필드에 파일이 없다는 검증 실패.

    app/core/errors.py의 처리기가 400 VALIDATION_ERROR로 바꾼다. 위치(loc)는 FastAPI가 본문 필드의
    검증 실패에 붙이는 모양 그대로이므로, detail의 field는 file이다.
    """
    return RequestValidationError(
        [
            {
                "type": "missing",
                "loc": ("body", FILE_FIELD),
                "msg": _MISSING_FILE_REASON,
                "input": None,
            }
        ]
    )


def _response(
    result: BundleLoadResult | MusicLoadResult,
) -> BookBundleLoadResponse | MusicBundleLoadResponse:
    """service의 결과를 API.md 4.9절의 그 종류의 응답으로 바꾼다. 빈 목록도 그대로 담는다.

    music.tracks는 service가 돌려준 순서(곡 ID의 오름차순) 그대로 담는다.
    """
    common = {
        "ignored_fields": [
            {"file": item.file, "field": item.field} for item in result.ignored_fields
        ],
        "normalized_embeddings": [
            {"file": item.file, "count": item.count} for item in result.normalized_embeddings
        ],
    }
    if isinstance(result, MusicLoadResult):
        return MusicBundleLoadResponse.model_validate(
            {
                "bundle_type": result.bundle_type,
                "music": {
                    "track_count": result.track_count,
                    "new_track_count": result.new_track_count,
                    "segment_count": result.segment_count,
                    "tracks": [
                        {"id": track.id, "version_no": track.version_no} for track in result.tracks
                    ],
                },
                **common,
            }
        )
    return BookBundleLoadResponse.model_validate(
        {
            "bundle_type": result.bundle_type,
            "book": {"id": result.book_id, "version_no": result.version_no},
            **common,
        }
    )
