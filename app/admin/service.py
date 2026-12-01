"""묶음 적재의 규칙(E3 S3.4). 동작 순서는 docs/API.md 4.9절의 그림과 같다.

1. 묶음을 읽는다(BundleReader). manifest.json을 읽지 못했으면 무엇을 검사할지 알 수 없으므로, 읽기의
   오류만으로 BUNDLE_INVALID를 올린다. 검증하지 않고 저장소도 부르지 않는다.
2. 등록된 임베딩 모델을 저장소에서 읽는다. 적재할 때마다 읽고 담아 두지 않는다(ADR-043).
3. 읽은 묶음을 검증한다(validate_book_bundle). 읽기의 오류가 있어도 읽은 부분은 검증한다. 한 번
   올려서 고칠 곳을 모두 알 수 있어야 하기 때문이다(ADR-044). 다만 검증이 종류나 버전을 받을 수 없어
   멈췄으면 그 오류 하나로 BUNDLE_INVALID를 올린다. 나머지 파일은 검사하지 않는 파일이므로 그 읽기
   오류도 응답하지 않는다(E3 S3.3, docs/API.md 4.9절).
4. 읽기의 오류와 검증의 오류를 이 순서로 합친다. 하나라도 있으면 BUNDLE_INVALID를 올리고 저장하지
   않는다. 묶음의 일부만 저장하는 경로는 없다(ADR-019). 오류의 수는 자르지 않는다.
5. 오류가 없으면 저장소에 새 버전으로 저장하고 결과를 돌려준다.

지키는 것:

- 포트(BundleReader, BookStore)와 검증 로직에만 기댄다. app/에서는 app/core/와
  app/admin/validation.py만 import하며, SQLAlchemy, app/books/, app/adapters/를 모른다(ADR-048).
- 받는 규격 버전 번호는 생성자로 받아 그대로 넘긴다. 설정을 읽지 않는다(ADR-049).
- 읽기와 검증은 이벤트 루프를 막지 않도록 스레드에서 돌린다. 큰 묶음을 읽는 몇 초 동안 다른 요청이
  멈추면 안 되기 때문이다. 저장소는 이벤트 루프에서 부른다. 데이터베이스 세션은 스레드를 넘지
  않는다.
- 저장 중에 난 예외는 잡지 않고 그대로 올린다. 경로에서 500 INTERNAL_ERROR가 되고 트랜잭션이
  되돌려진다. 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
- 로그에는 책의 ID, 버전 번호, 수만 남긴다. 문장의 본문, 캡션, 오류의 reason은 남기지 않는다.
  reason에는 묶음의 값이 들어 있을 수 있다.
- 응답에 담는 파일 이름, 필드 이름, reason은 UTF-8로 나타낼 수 있게 바꾼다. manifest.json의 이름과
  JSONL의 키에는 JSON의 이스케이프로 짝이 없는 서로게이트가 들어올 수 있으며, 그대로 담으면 응답을
  만들지 못해 500이 된다. 그 글자는 \\ud800 같은 글자로 적는다.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from app.admin.validation import (
    BOOK_BUNDLE_TYPE,
    IgnoredField,
    NormalizedEmbeddings,
    validate_book_bundle,
)
from app.core.errors import AppError, DetailItems, ErrorKind
from app.core.ports import BookStore, BundleError, BundleReader

logger = logging.getLogger(__name__)

# 묶음 자체의 문제. detail은 _detail_item이 만드는 오류 항목의 목록이며, 그 모양을 OpenAPI 문서에도
# 싣는다(docs/API.md 4.9절, ADR-052). 적재 경로가 이 오류를 raises로 적는다.
BUNDLE_INVALID = ErrorKind(
    422,
    "BUNDLE_INVALID",
    "묶음이 규격에 맞지 않습니다.",
    when="올린 산출물 묶음이 규격에 어긋날 때. detail에 어긋난 곳을 모두 담는다",
    detail_items=DetailItems(
        "BundleInvalidDetail",
        {
            "title": "BundleInvalidDetail",
            "type": "object",
            "properties": {
                "file": {"title": "File", "type": "string"},
                "line_no": {"title": "Line No", "type": "integer"},
                "reason": {"title": "Reason", "type": "string"},
            },
            "required": ["file", "reason"],
        },
    ),
)


@dataclass(frozen=True)
class BundleLoadResult:
    """적재의 결과(docs/API.md 4.9절의 성공 응답).

    ignored_fields와 normalized_embeddings는 검증이 돌려준 항목을 같은 순서로 담되, 파일 이름과 필드
    이름의 짝이 없는 서로게이트를 응답에 담을 수 있는 글자로 바꾼 값이다. 없으면 빈 튜플이다.
    """

    bundle_type: str  # "book"
    book_id: str
    version_no: int
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]


class BundleService:
    def __init__(
        self, *, reader: BundleReader, store: BookStore, book_schema_version_no: int
    ) -> None:
        self._reader = reader
        self._store = store
        self._book_schema_version_no = book_schema_version_no

    async def load(self, data: bytes) -> BundleLoadResult:
        """올린 묶음 파일의 바이트를 읽고, 검증하고, 저장한다.

        묶음이 규격에 어긋나면 AppError(422, BUNDLE_INVALID)를 올린다. 저장소가 던진 예외는 그대로
        올라간다.
        """
        bundle = await asyncio.to_thread(self._reader.read, data)
        if not bundle.manifest_read:
            raise _rejected(read_errors=bundle.errors, validation_errors=())

        registered_models = await self._store.list_embedding_models()
        validation = await asyncio.to_thread(
            validate_book_bundle,
            bundle,
            registered_models=registered_models,
            accepted_schema_version_no=self._book_schema_version_no,
        )
        if validation.stopped:
            raise _rejected(read_errors=(), validation_errors=validation.errors)
        if bundle.errors or validation.errors:
            raise _rejected(read_errors=bundle.errors, validation_errors=validation.errors)
        book = validation.book
        if book is None:
            # validate_book_bundle은 오류가 없으면 책을 돌려준다. 이 약속이 깨진 것은 묶음의 문제가
            # 아니므로 BUNDLE_INVALID로 응답하지 않는다.
            raise RuntimeError("검증이 오류 없이 끝났지만 저장할 책을 돌려주지 않았습니다.")

        version_no = await self._store.save_book_version(book)
        logger.info(
            "책 묶음 적재: 책 %s, 버전 %d, 장면 %d개, 무시한 필드 %d개, 정규화한 벡터 %d개",
            book.id,
            version_no,
            len(book.scenes),
            len(validation.ignored_fields),
            sum(item.count for item in validation.normalized_embeddings),
        )
        return BundleLoadResult(
            bundle_type=BOOK_BUNDLE_TYPE,
            book_id=book.id,
            version_no=version_no,
            ignored_fields=tuple(
                IgnoredField(file=_displayable(item.file), field=_displayable(item.field))
                for item in validation.ignored_fields
            ),
            normalized_embeddings=tuple(
                NormalizedEmbeddings(file=_displayable(item.file), count=item.count)
                for item in validation.normalized_embeddings
            ),
        )


def _rejected(
    *, read_errors: Sequence[BundleError], validation_errors: Sequence[BundleError]
) -> AppError:
    """읽기의 오류를 먼저, 검증의 오류를 다음에 담은 BUNDLE_INVALID. 거부한 사실과 수를 남긴다."""
    errors = [*read_errors, *validation_errors]
    logger.info(
        "책 묶음 거부: 오류 %d개 (읽기 %d개, 검증 %d개)",
        len(errors),
        len(read_errors),
        len(validation_errors),
    )
    return BUNDLE_INVALID.error(detail=[_detail_item(error) for error in errors])


def _detail_item(error: BundleError) -> dict[str, object]:
    """docs/API.md 4.9절의 오류 항목. line_no는 있을 때만 넣고 null을 넣지 않는다.

    모양을 바꾸면 BUNDLE_INVALID의 detail_items도 함께 고친다. OpenAPI 문서가 그것을 싣는다.
    """
    item: dict[str, object] = {
        "file": _displayable(error.file),
        "reason": _displayable(error.reason),
    }
    if error.line_no is not None:
        item["line_no"] = error.line_no
    return item


def _displayable(text: str) -> str:
    """응답에 담을 수 있는 글자. 짝이 없는 서로게이트만 \\ud800 같은 글자로 바꾸고 나머지는 둔다."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")
