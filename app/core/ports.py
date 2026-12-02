"""핵심 로직이 바깥 세계에 기대하는 기능의 약속(포트). 구조는 docs/ARCHITECTURE.md 8절에 있다.

이 파일에는 선언만 둔다. 포트는 특정 기술의 이름을 알지 못하며, 실제 구현은 app/adapters/의
어댑터나 기능 폴더의 repository가 맡는다. 그 기능의 Epic이 필요한 포트만 여기에 더한다.

app/core/는 기능 폴더를 import하지 않는다. 핵심 로직이 저장소에 기대하는 약속(관문의 LoginLookup,
로그인 service의 AuthStore, 묶음 적재 service의 BookStore, 독자용 조회 service의 BookReader)과 그
약속이 주고받는 레코드도 포트이므로 여기에 둔다. Protocol은 이 파일에만 선언한다(ADR-029).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class AllowedEmail:
    """허용 목록의 행 하나."""

    email: str
    role: str  # "user" 또는 "admin"
    created_at: datetime


@dataclass(frozen=True)
class UserRecord:
    """users의 행 하나."""

    id: UUID
    email: str
    google_sub: str
    display_name: str | None


@dataclass(frozen=True)
class ActiveLogin:
    """만료되지 않은 로그인 상태 하나와 그 사용자.

    allowed는 그 사용자의 이메일에 해당하는 허용 목록 행이며, 없으면 None이다.
    """

    user: UserRecord
    session_created_at: datetime
    allowed: AllowedEmail | None


class AuthStore(Protocol):
    """로그인 service(app/auth/service.py)가 저장소에 기대하는 것.

    app/auth/repository.py의 AuthRepository가 구조적으로 만족하며, 라우터의 의존성이 넣는다.
    커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
    """

    async def get_allowed_email(self, email: str) -> AllowedEmail | None: ...

    async def find_users_by_email_or_sub(
        self, *, email: str, google_sub: str
    ) -> list[UserRecord]: ...

    async def create_user(
        self, *, email: str, google_sub: str, display_name: str | None
    ) -> UserRecord | None:
        """같은 이메일이나 같은 google_sub의 행이 이미 있으면 만들지 않고 None을 돌려준다."""
        ...

    async def update_display_name(self, user_id: UUID, display_name: str | None) -> None: ...

    async def add_login_session(
        self, *, token_hash: str, user_id: UUID, expires_at: datetime
    ) -> None: ...

    async def delete_login_session(self, token_hash: str) -> None: ...

    async def delete_expired_login_sessions(self, user_id: UUID) -> None: ...


class LoginLookup(Protocol):
    """관문(app/core/gate.py)이 로그인 상태를 찾는 곳.

    app/auth/repository.py의 AuthRepository가 구조적으로 만족하며, create_app()이 넣는다.
    요청마다 저장소에서 읽어야 하며 읽은 값을 담아 두면 안 된다(ADR-024). 로그인 상태의 행을
    바꾸지 않는다(ADR-027).
    """

    async def find_active_login(self, token_hash: str) -> ActiveLogin | None:
        """쿠키 값의 해시로 만료되지 않은 로그인 상태를 찾는다. 없거나 만료됐으면 None이다."""
        ...


@dataclass(frozen=True)
class Identity:
    """Google이 확인해 준 신원. 이메일은 Google이 준 그대로다(소문자로 바꾸는 것은 service의 일)."""

    sub: str
    email: str
    email_verified: bool
    name: str | None


class LoginFailedError(Exception):
    """Google과의 로그인이 끝나지 못했다.

    메시지에는 원인(예: "토큰 교환이 400으로 실패", "ID 토큰의 aud가 다름")만 적는다.
    code, code_verifier, 토큰, 클라이언트 비밀값은 메시지에 넣지 않는다.
    """


class IdentityProvider(Protocol):
    """로그인한 사람의 신원을 확인해 주는 바깥 서비스(docs/ARCHITECTURE.md 8절).

    email_verified가 false인 신원을 거르는 것은 어댑터가 아니라 service의 일이다. 어댑터는 Google이
    준 값을 그대로 돌려준다.
    """

    def authorization_url(self, *, state: str, nonce: str, code_verifier: str) -> str:
        """Google의 인가 주소.

        state와 nonce를 붙이고, code_verifier로 만든 code_challenge(S256)를 붙인다.
        """
        ...

    async def exchange_code(
        self, *, code: str, code_verifier: str, expected_nonce: str
    ) -> Identity:
        """code를 토큰으로 바꾸고 ID 토큰의 클레임을 모두 확인해서 신원을 돌려준다.

        통신 실패, 오류 응답, 형식이 틀린 응답, 클레임이 하나라도 맞지 않는 경우에 모두
        LoginFailedError 하나만 낸다.
        """
        ...


# --- 묶음 읽기 (ADR-048) ------------------------------------------------------------


@dataclass(frozen=True)
class BundleError:
    """묶음에서 찾은 오류 하나. docs/API.md 4.9절의 오류 항목(file, line_no, reason)과 같다.

    file은 오류가 난 파일의 이름이다. 묶음 파일 자체의 문제(묶음 파일로 읽을 수 없음, 푼 크기의
    초과)는 가리킬 파일이 없으므로 ""이다. line_no는 JSONL의 줄에서 난 오류에만 있고 1부터 센다.
    manifest.json과 벡터 파일의 오류에는 없다.
    """

    file: str
    reason: str
    line_no: int | None = None


@dataclass(frozen=True)
class JsonLine:
    """JSONL 파일의 한 줄을 JSON으로 읽은 것.

    line_no는 파일의 첫 줄을 1로 세며 빈 줄도 센다. 텍스트 편집기가 보여 주는 줄 번호와 같다.
    value는 그 줄을 JSON으로 읽은 값이며 객체가 아닐 수도 있다.
    """

    line_no: int
    value: object


@dataclass(frozen=True)
class VectorRow:
    """벡터 파일의 한 행. 읽은 값을 검사하지 않고 그대로 담는다.

    id는 id 열의 값이며 문자열이 아닐 수도 있다. embedding은 embedding 열의 값이며 실수가 아닌 것이
    섞였을 수도 있고, 그 행의 값이 null이면 None이다. 값의 수, NaN, 길이를 보는 것은 검증 로직의
    일이다.
    """

    id: object
    embedding: Sequence[object] | None


@dataclass(frozen=True)
class ReadBundle:
    """BundleReader가 읽은 묶음. 규격을 검사하기 전의 값이다.

    - manifest_read는 manifest.json을 JSON으로 읽었는지다. 읽지 못했으면 manifest는 None이며,
      manifest.json에 JSON의 null이 적힌 경우와는 manifest_read로 가른다.
    - jsonl_files와 vector_files의 키는 manifest.json의 files에 적힌 파일 이름 문자열 그대로다.
    - 읽지 못한 파일은 jsonl_files와 vector_files에 키가 없고, 그 대신 errors에 그 파일의 오류가
      있다.
    - JSON으로 읽지 못한 줄은 그 파일의 줄 목록에서 빠지고, errors에 그 line_no의 오류가 있다.
      빈 줄은 오류가 아니며 줄 목록에도 넣지 않는다.

    검증 로직(app/admin/)은 이것으로 "읽지 못해서 검사할 수 없는 것"을 가려내어, 그 때문에 따라
    나오는 오류를 만들지 않는다.
    """

    manifest_read: bool
    manifest: object
    jsonl_files: Mapping[str, Sequence[JsonLine]]
    vector_files: Mapping[str, Sequence[VectorRow]]
    errors: Sequence[BundleError]


class BundleReader(Protocol):
    """산출물 묶음을 읽는 곳(docs/ARCHITECTURE.md 8절, ADR-048).

    app/adapters/bundle.py의 어댑터가 구조적으로 만족하며, create_app()이 넣는다.
    """

    def read(self, data: bytes) -> ReadBundle:
        """올린 묶음 파일의 바이트를 읽는다.

        예외를 던지지 않는다. 읽지 못한 것은 모두 errors로 돌려준다. 규격(필수 필드, 값의 범위,
        참조, 벡터의 값)은 검사하지 않으며, 그것은 검증 로직의 일이다. 하는 판단은 "읽을 수
        있는가"뿐이다. 동기 함수다. 부르는 쪽(service)이 이벤트 루프를 막지 않도록 스레드에서
        돌린다.
        """
        ...


# --- 책 저장 (ADR-048) ----------------------------------------------------------------


@dataclass(frozen=True)
class EmbeddingModelInfo:
    """등록된 임베딩 모델 하나(embedding_models의 행). 이름과 차원은 저장된 값 그대로다(ADR-043)."""

    name: str
    dim: int


@dataclass(frozen=True)
class MentionedTrack:
    """장면의 본문에 직접 언급된 곡 하나. 받은 문자열을 그대로 담는다(ADR-042)."""

    title: str
    artist: str | None


@dataclass(frozen=True)
class ChapterToStore:
    """저장할 챕터 하나.

    content는 {"paragraphs": [...]}이며, paragraphs는 docs/API.md 4.6절 응답의 paragraphs와 같은
    모양이다. 첫 문장 인덱스와 마지막 문장 인덱스는 챕터의 양 끝 문장이며 둘 다 챕터에 든다.
    """

    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    content: Mapping[str, object]


@dataclass(frozen=True)
class SceneToStore:
    """저장할 장면 하나.

    external_id는 묶음의 장면 ID 그대로다. 평가 라벨 네 값은 묶음에 없으면 None이다(ADR-041).
    mentioned_tracks는 언급된 곡이 없으면 빈 튜플이다. embeddings는 모델 이름에서 벡터로 가며,
    벡터는 이미 길이가 1이다. 정규화는 검증 로직이 끝낸다(ADR-045).
    """

    external_id: str
    start_sentence_idx: int
    end_sentence_idx: int
    caption: str
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    mentioned_tracks: tuple[MentionedTrack, ...]
    embeddings: Mapping[str, Sequence[float]]


@dataclass(frozen=True)
class BookToStore:
    """검증을 마친 책 한 권. 챕터와 장면은 묶음에 적힌 순서다. 저자가 없으면 author는 None이다."""

    id: str
    title: str
    author: str | None
    language: str
    chapters: tuple[ChapterToStore, ...]
    scenes: tuple[SceneToStore, ...]


class BookStore(Protocol):
    """묶음 적재 service(app/admin/service.py)가 책을 저장하는 곳(ADR-048).

    app/books/repository.py의 repository가 구조적으로 만족하며, app/admin/router.py가 그 의존성
    함수로 넣는다(ADR-033).
    """

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        """등록된 임베딩 모델을 모두 돌려준다.

        부를 때마다 저장소에서 읽는다. 읽은 값을 담아 두지 않는다(ADR-043).
        """
        ...

    async def save_book_version(self, book: BookToStore) -> int:
        """검증을 마친 책 한 권을 새 버전으로 저장하고 그 version_no를 돌려준다.

        처음 저장하는 책은 1이고, 같은 id의 책을 저장할 때마다 1씩 커진다. 이전 버전의 행은
        지우거나 고치지 않는다(ADR-013). 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스
        세션이 정한다.
        """
        ...


# --- 독자용 책 읽기 (ADR-056) -----------------------------------------------------------


@dataclass(frozen=True)
class BookListEntry:
    """책 목록의 항목 하나. chapter_count는 최신 버전의 챕터 수다."""

    id: str
    title: str
    author: str | None
    language: str
    chapter_count: int


@dataclass(frozen=True)
class ChapterOutline:
    """챕터의 번호, 제목, 문장 범위. 본문은 담지 않는다."""

    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int


@dataclass(frozen=True)
class BookOutline:
    """책 한 권의 정보와 최신 버전의 챕터 목록. chapters는 chapter_no의 오름차순이다."""

    id: str
    title: str
    author: str | None
    language: str
    version_no: int
    chapters: tuple[ChapterOutline, ...]


@dataclass(frozen=True)
class ChapterBody:
    """최신 버전의 챕터 하나의 본문.

    paragraphs는 저장된 chapters.content의 paragraphs 그대로이며, docs/API.md 4.6절 응답의
    paragraphs와 같은 모양이다.
    """

    book_id: str
    version_no: int
    chapter_no: int
    title: str
    paragraphs: Sequence[Mapping[str, object]]


class BookReader(Protocol):
    """독자용 조회 service(app/books/service.py)가 책을 읽는 곳(ADR-056).

    app/books/repository.py의 repository가 구조적으로 만족하며, app/books/router.py가 그 의존성
    함수로 넣는다(ADR-033).

    - 언제나 is_current인 버전만 읽는다. 버전을 고르는 기능은 없다. 독자에게는 최신 버전만
      보인다(ADR-013).
    - 장면을 읽는 기능이 없고, 레코드에도 장면의 범위, 캡션, 평가 라벨, 언급된 곡, 벡터를 담지
      않는다. 어느 장면의 곡을 틀지는 백엔드가 판단하며 독자는 장면을 모른다(ADR-005).
    - 없는 대상은 예외가 아니라 None으로 알린다. 404로 바꾸는 것은 service의 일이다. 데이터베이스가
      담을 수 없는 값(32비트 정수를 넘는 번호, U+0000이 든 책 ID)도 데이터베이스의 오류를 올리지
      않고 None이다(ADR-054).
    - 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def list_books(self) -> list[BookListEntry]:
        """책을 모두 처음 적재한 순서로 돌려준다.

        순서는 books.created_at의 오름차순이고, 같으면 id의 순서다. 같은 책을 다시 적재해도 순서는
        바뀌지 않는다(ADR-054). 책이 없으면 빈 목록이다.
        """
        ...

    async def get_book(self, book_id: str) -> BookOutline | None:
        """책 한 권의 정보와 최신 버전의 챕터 목록을 돌려준다. 그런 책이 없으면 None이다.

        chapters는 chapter_no의 오름차순이다. 챕터의 본문은 읽지 않는다.
        """
        ...

    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None:
        """최신 버전의 챕터 하나를 본문과 함께 돌려준다.

        그런 책이 없거나 그 책의 최신 버전에 chapter_no의 챕터가 없으면 None이다. 본문은 저장된
        chapters.content의 paragraphs 그대로이며, 문단이나 문장을 다시 나누지 않는다(ADR-012).
        """
        ...
