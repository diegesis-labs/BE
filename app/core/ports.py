"""핵심 로직이 바깥 세계에 기대하는 기능의 약속(포트). 구조는 docs/ARCHITECTURE.md 8절에 있다.

이 파일에는 선언만 둔다. 포트는 특정 기술의 이름을 알지 못하며, 실제 구현은 app/adapters/의
어댑터나 기능 폴더의 repository가 맡는다. 그 기능의 Epic이 필요한 포트만 여기에 더한다. 바깥
세계와 닿는 포트(IdentityProvider, BundleReader, ObjectStorage, Spotify 연결 service의
SpotifyProvider와 TokenCipher)는 app/adapters/의 어댑터가 구현한다.

app/core/는 기능 폴더를 import하지 않는다. 핵심 로직이 저장소에 기대하는 약속(관문의 LoginLookup,
로그인 service의 AuthStore, 묶음 적재 service의 BookStore와 MusicStore, 독자용 조회 service의
BookReader와 ReadingProgressStore, 관리자용 조회 service의 BookInspector와 TrackInspector, 위치
알림 service의 SceneReader, VectorSearch, RecommendationStore, ReactionStateReader, 반응 기록
service의 ReactionTargetReader와 ReactionStore, Spotify 연결 service의 SpotifyConnectionStore)과 그
약속이 주고받는 레코드도 포트이므로 여기에 둔다. Protocol은 이 파일에만 선언한다(ADR-029).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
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


# --- 스트리밍 서비스 (ADR-075) ------------------------------------------------------------

# 스트리밍 서비스의 이름. 타입 검사에만 쓰는 이름이며, 실행할 때에는 등록표(app/core/streaming.py)에
# 있는 이름이면 쌍의 서비스로 받는다. 서비스를 더할 때 여기에 값 하나와 등록표에 한 줄을 더한다.
StreamingService = Literal["spotify"]


@dataclass(frozen=True)
class StreamingTrackRef:
    """스트리밍 서비스의 곡 하나를 가리키는 값. 서비스의 이름과 그 서비스의 곡 ID의 쌍이다(ADR-075).

    이 값은 서비스의 이름이 붙은 필드를 알지 못한다. 서비스마다의 필드 이름과 곡 ID의 형식은 등록표
    (app/core/streaming.py)에만 있으며, 묶음의 항목, 저장된 JSON, 응답, 선곡 기록의 열과 이 값
    사이는 등록표의 기능으로 바꾼다. track_id는 형식을 지난 값을 받은 글자 그대로 담는다.
    """

    service: StreamingService
    track_id: str


# --- 책 저장 (ADR-048) ----------------------------------------------------------------


@dataclass(frozen=True)
class EmbeddingModelInfo:
    """등록된 임베딩 모델 하나(embedding_models의 행). 이름과 차원은 저장된 값 그대로다(ADR-043)."""

    name: str
    dim: int


@dataclass(frozen=True)
class MentionedTrack:
    """장면의 본문에 직접 언급된 곡 하나. 받은 문자열을 그대로 담는다(ADR-042).

    refs는 그 곡을 스트리밍 서비스에서 가리키는 쌍의 목록이며 등록표(app/core/streaming.py)의
    순서다. 쌍이 없는 곡은 빈 튜플이며, 쌍을 넘기지 않고 만들면 빈 튜플이 된다. 서비스마다의
    필드는 등록표의 필드이고, 이 레코드는 그 이름을 알지 못한다(ADR-068, ADR-075).
    """

    title: str
    artist: str | None
    refs: tuple[StreamingTrackRef, ...] = ()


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


# --- 음악 저장 (ADR-060, ADR-066) -----------------------------------------------------


@dataclass(frozen=True)
class SegmentToStore:
    """저장할 구간 하나.

    external_id는 묶음의 구간 ID 그대로다. start_ms와 end_ms는 곡의 음원 파일에서 구간이 시작하고
    끝나는 위치이며 밀리초다. 평가 라벨 네 값은 묶음에 없으면 None이다(ADR-041). embeddings는 모델
    이름에서 벡터로 가며, 벡터는 이미 길이가 1이다. 정규화는 검증 로직이 끝낸다(ADR-045).
    """

    external_id: str
    start_ms: int
    end_ms: int
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    embeddings: Mapping[str, Sequence[float]]


@dataclass(frozen=True)
class TrackToStore:
    """검증을 마친 곡 하나.

    id는 AI 레포가 붙인 곡 ID 그대로다. storage_key는 오브젝트 저장소 안의 키이며, 묶음에 적힌 음원
    파일의 이름 앞에 "audio/"를 붙인 값이다(ADR-062). segments는 묶음에 적힌 순서이며, 구간이 없는
    곡이면 빈 튜플이다(ADR-060).
    """

    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str
    segments: tuple[SegmentToStore, ...]


@dataclass(frozen=True)
class LoadedTrack:
    """이미 적재된 곡 하나의 ID와 음원 키(tracks의 id와 storage_key)."""

    id: str
    storage_key: str


@dataclass(frozen=True)
class SavedTrackVersion:
    """저장한 곡 하나와 그 곡에 새로 만든 버전.

    id는 곡 ID이고 version_no는 새 버전의 번호다. is_new는 이번 저장으로 처음 적재된 곡인지다.
    """

    id: str
    version_no: int
    is_new: bool


class MusicStore(Protocol):
    """묶음 적재 service(app/admin/service.py)가 음악을 저장하는 곳(ADR-066).

    app/music/repository.py의 저장소가 구조적으로 만족하며, app/admin/router.py가 그 의존성 함수로
    넣는다(ADR-033). 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
    """

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        """등록된 임베딩 모델을 모두 돌려준다.

        부를 때마다 저장소에서 읽는다. 읽은 값을 담아 두지 않는다(ADR-043).
        """
        ...

    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]:
        """track_ids에 든 ID를 가졌거나 storage_keys에 든 음원 키를 가진, 이미 적재된 곡을 돌려준다.

        적재 service는 이것으로 다시 올린 곡의 음원 파일이 바뀌지 않았는지(AI_CONTRACT.md 3.5절)와
        다른 곡이 이미 같은 음원 파일을 가리키는지(ADR-065)를 확인한다.

        - 두 목록이 모두 비어 있으면 빈 목록이다.
        - 받은 ID와 키에 해당하는 곡만 읽는다. 전체 곡을 읽지 않는다.
        - 데이터베이스가 담을 수 없는 문자열(U+0000, 짝이 없는 서로게이트)이 들어 있어도 예외를
          올리지 않고 그 값을 없는 것으로 다룬다. 그런 값을 가진 곡은 적재되어 있을 수 없기
          때문이다.
        - 한 곡은 한 번만 든다. 순서는 정하지 않는다.
        """
        ...

    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]:
        """검증을 마친 곡들을 곡마다 새 버전으로 저장하고, 곡마다 새로 만든 버전을 돌려준다.

        - 돌려주는 목록은 곡 ID의 오름차순이다. 적재 응답의 music.tracks가 이 순서다(API.md 4.9절).
        - 처음 저장하는 곡은 버전 1이고 is_new가 참이다. 그 곡의 is_excluded는 false다.
        - 이미 있는 곡은 그 곡의 가장 큰 version_no에 1을 더한 버전이 되고 is_new가 거짓이다.
          tracks의 행은 제목, 아티스트, 길이, 라이선스, 저작자 표기와 updated_at만 바꾸고,
          created_at, storage_key, is_excluded는 바꾸지 않는다(ADR-060, D-62).
        - 이미 있는 곡의 storage_key가 넘겨받은 값과 다르면 새 버전을 만들지 않고 예외를 올린다.
          구간과 벡터가 다른 음원 파일을 기준으로 만든 것이기 때문이다(ADR-061). 검증이 이미 적재된
          곡을 읽은 뒤에 다른 적재가 같은 곡을 먼저 넣은 경우다. 이 예외는 묶음의 문제로 바꾸지
          않으며, 요청의 트랜잭션이 되돌려진다.
        - 새 버전이 그 곡의 현재 버전(is_current)이 된다. 이전 버전의 행은 is_current만 내리고, 그
          버전과 구간과 벡터를 지우거나 고치지 않는다(ADR-060).
        - 구간이 없는 곡도 새 버전을 만든다.
        - 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
        """
        ...


# --- 음원 저장소 (ADR-062, ADR-064, ADR-065) -------------------------------------------


class ObjectStorageError(Exception):
    """음원 저장소를 쓸 수 없다.

    저장소에 닿지 못했거나, 권한이 없거나, 응답을 해석할 수 없거나, 설정이 없어 쓸 수 없는 경우에
    모두 이 예외 하나를 낸다. 묶음의 문제가 아니므로 부르는 쪽은 이것을 BUNDLE_INVALID나 "음원이
    없음"으로 바꾸지 않는다. 공통 에러 처리가 500 INTERNAL_ERROR로 응답한다(ADR-061). 메시지에
    토큰의 값과 서명된 주소의 쿼리를 넣지 않는다.
    """


@dataclass(frozen=True)
class SignedUrl:
    """음원 하나의 서명된 주소와 그 주소가 만료되는 시각. expires_at은 시간대가 UTC인 값이다."""

    url: str
    expires_at: datetime


class ObjectStorage(Protocol):
    """음원 파일을 보관하는 오브젝트 저장소(docs/ARCHITECTURE.md 8절, ADR-062, ADR-064).

    app/adapters/storage.py의 어댑터가 구조적으로 만족하며, create_app()이 app/core/storage.py의
    set_object_storage_factory로 넣는다. 부르는 쪽은 get_object_storage로 받는다.

    - 두 기능 모두 동기 함수다.
    - 저장소에 쓰거나 저장소에서 지우는 기능이 없다. 백엔드의 토큰은 읽기 전용이고, 로컬과 운영이
      같은 버킷을 쓰기 때문이다(ADR-064).
    - 저장소에 닿지 못했거나 설정이 없어 쓸 수 없으면 두 기능 모두 ObjectStorageError를 던진다.
      "모두 있음"이나 "모두 없음"으로 답하지 않는다(ADR-061, ADR-064).
    """

    def sign_get_url(self, key: str) -> SignedUrl:
        """음원의 키로, 그 음원을 GET으로 받는 서명된 주소와 그 주소가 만료되는 시각을 만든다.

        네트워크에 요청하지 않는다. 계산만으로 끝나므로 곡을 조회하는 요청이 저장소의 상태에 기대지
        않는다.
        """
        ...

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        """받은 키 가운데 저장소에 없는 키를 받은 순서대로 돌려준다. 모두 있으면 빈 목록이다.

        네트워크를 기다리므로, 부르는 service가 이벤트 루프를 막지 않도록 스레드에서 부른다. 키의
        목록을 받아 견주는지 키마다 묻는지는 구현의 일이다(ADR-065).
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


# --- 읽은 위치 (ADR-070, ADR-072) -------------------------------------------------------


@dataclass(frozen=True)
class ReadingPosition:
    """사용자가 책 한 권에서 마지막으로 본 페이지의 챕터 번호와 첫 문장 인덱스."""

    chapter_no: int
    first_sentence_idx: int


class ReadingProgressStore(Protocol):
    """독자용 service(app/books/service.py)가 읽은 위치를 저장하고 읽는 곳(ADR-070, ADR-072).

    app/books/repository.py의 저장소가 BookStore, BookReader, BookInspector와 함께 구조적으로
    만족한다. 그래서 메서드의 이름은 그 세 포트의 것과 겹치지 않는다.

    - 읽은 위치는 사용자와 책의 쌍마다 하나다. 다른 사용자나 다른 책의 값을 건드리지 않는다.
    - 검증을 마친 값만 받는다. 책이나 챕터가 있는지, 문장 인덱스가 범위 안인지를 이 포트가 다시
      확인하지 않는다. 검증은 service의 일이다.
    - 커밋하지 않는다. 트랜잭션은 요청마다의 데이터베이스 세션이 끝낸다.
    - 책을 읽는 포트 BookReader와 따로다. BookReader에는 쓰는 기능을 더하지 않는다(ADR-070).
    """

    async def save_position(self, user_id: UUID, book_id: str, position: ReadingPosition) -> None:
        """그 사용자와 책의 쌍에 읽은 위치를 저장한다. 값이 없으면 넣고, 있으면 바꾼다."""
        ...

    async def get_position(self, user_id: UUID, book_id: str) -> ReadingPosition | None:
        """그 사용자와 책의 쌍에 저장된 읽은 위치. 저장한 적이 없으면 None이다.

        예외를 던지지 않는다. 저장된 값을 그대로 돌려주며, 그 값이 책의 최신 버전의 범위 안인지는
        가리지 않는다. 가리는 일은 service가 한다.
        """
        ...


# --- 관리자용 책 조회 (ADR-053, ADR-056) ------------------------------------------------


@dataclass(frozen=True)
class InspectedBookEntry:
    """관리자용 책 목록의 항목 하나.

    책 정보(제목, 저자, 언어, 두 시각)는 books의 값이다(ADR-047). current_version_no는 is_current인
    버전의 번호이고, version_count는 저장된 버전의 수다. created_at은 처음 적재한 시각
    (books.created_at), updated_at은 마지막으로 적재한 시각(books.updated_at)이며 시간대가 있다.
    """

    id: str
    title: str
    author: str | None
    language: str
    current_version_no: int
    version_count: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InspectedVersionEntry:
    """책의 버전 하나. created_at은 그 버전을 적재한 시각(book_versions.created_at)이다."""

    version_no: int
    is_current: bool
    created_at: datetime


@dataclass(frozen=True)
class InspectedBook:
    """책 한 권의 정보와 버전의 목록. versions는 version_no의 내림차순이다.

    책 정보는 books의 값이다(ADR-047). is_current인 버전은 versions에 하나뿐이다.
    """

    id: str
    title: str
    author: str | None
    language: str
    created_at: datetime
    updated_at: datetime
    versions: tuple[InspectedVersionEntry, ...]


@dataclass(frozen=True)
class InspectedChapterOutline:
    """버전의 챕터 하나. 본문은 담지 않는다.

    scene_count는 그 챕터의 문장 범위와 한 문장이라도 겹치는 장면, 곧 그 챕터에 걸친 장면의 수다.
    "걸친다"의 뜻은 BookInspector의 docstring에 있다. 걸친 장면이 없으면 0이다.
    """

    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    scene_count: int


@dataclass(frozen=True)
class InspectedEmbeddingModel:
    """그 버전의 장면 벡터가 저장된 모델 하나. scene_count는 그 모델의 벡터가 있는 장면의 수다.

    벡터의 값은 담지 않는다(ADR-053).
    """

    name: str
    dim: int
    scene_count: int


@dataclass(frozen=True)
class InspectedVersion:
    """버전 하나의 요약. chapters는 번호순, embedding_models는 이름의 오름차순이다.

    - is_current와 created_at은 그 버전(book_versions)의 값이다.
    - chapter_count, sentence_count, scene_count는 그 버전에 저장된 챕터, 문장, 장면의 수다.
      sentence_count는 챕터들의 last_sentence_idx 가운데 가장 큰 값에 1을 더한 값이며, 본문을
      읽어서 세지 않는다.
    - chapters에는 장면이 걸치지 않은 챕터도 scene_count 0으로 든다. 경계를 넘는 장면은 걸친
      챕터마다 세므로, 챕터들의 scene_count의 합은 버전의 scene_count보다 클 수 있다.
    - embedding_models에는 그 버전의 장면에 벡터가 하나라도 저장된 모델만 든다(ADR-053).
    """

    book_id: str
    version_no: int
    is_current: bool
    created_at: datetime
    chapter_count: int
    sentence_count: int
    scene_count: int
    chapters: tuple[InspectedChapterOutline, ...]
    embedding_models: tuple[InspectedEmbeddingModel, ...]


@dataclass(frozen=True)
class InspectedScene:
    """저장된 장면 하나. 벡터의 값은 담지 않는다(ADR-053).

    - external_id는 묶음의 장면 ID(scenes.external_id)다. 데이터베이스의 scenes.id(UUID)가 아니다.
    - 범위는 저장된 값 그대로이며 챕터에 맞춰 자르지 않는다(ADR-053).
    - 평가 라벨 네 값은 저장되지 않았으면 None이다. 빈 목록이나 0으로 바꾸지 않는다(ADR-041).
    - mentioned_tracks는 저장된 순서이며, 언급된 곡이 없으면 빈 튜플이다. 아티스트가 없으면 그
      곡의 artist는 None이다. 빈 문자열로 바꾸지 않는다(ADR-042).
    - embedding_models는 이 장면의 벡터가 저장된 모델의 이름이며 이름의 오름차순이다.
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
    embedding_models: tuple[str, ...]


@dataclass(frozen=True)
class InspectedChapter:
    """버전의 챕터 하나의 본문과, 그 챕터에 걸친 장면. scenes는 start_sentence_idx의 오름차순이다.

    paragraphs는 저장된 chapters.content의 paragraphs 그대로이며, docs/API.md 4.6절 응답의
    paragraphs와 같은 모양이다. scenes에는 그 챕터에 걸친 장면이 모두 들며, 없으면 빈 튜플이다.
    그 길이는 버전 요약에서 그 챕터의 scene_count와 같다.
    """

    book_id: str
    version_no: int
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    paragraphs: Sequence[Mapping[str, object]]
    scenes: tuple[InspectedScene, ...]


class BookInspector(Protocol):
    """관리자용 조회 service(app/admin/books_service.py)가 적재된 책을 읽는 곳(ADR-056).

    app/books/repository.py의 repository가 BookReader와 함께 구조적으로 만족하며,
    app/admin/books_router.py가 그 의존성 함수로 넣는다(ADR-033). 그래서 메서드의 이름은
    BookReader의 것과 겹치지 않는다.

    - 옛 버전을 포함해 모든 버전을 읽는다(ADR-053). 책 정보(제목, 저자, 언어, 두 시각)는 어느
      버전을 읽든 books의 값이다(ADR-047).
    - 순서: 책은 처음 적재한 순서(books.created_at의 오름차순, 같으면 id의 순서), 버전은
      version_no의 내림차순, 챕터는 chapter_no의 오름차순, 장면은 start_sentence_idx의 오름차순,
      임베딩 모델의 이름은 오름차순이다.
    - 장면이 챕터에 걸쳤다는 것은 장면의 시작 문장이 챕터의 마지막 문장보다 뒤가 아니고, 장면의
      끝 문장이 챕터의 첫 문장보다 앞이 아니라는 뜻이다(start_sentence_idx <= last_sentence_idx
      이고 end_sentence_idx >= first_sentence_idx). 양 끝의 문장도 범위에 든다. 챕터별 장면의
      수와 챕터 조회의 장면 목록은 이 같은 기준을 쓴다.
    - 벡터의 값을 읽지 않는다. 벡터에 관해 읽는 것은 어느 장면에 어느 모델의 행이 있는지뿐이다
      (ADR-053).
    - 다른 책의 버전, 같은 책의 다른 버전의 챕터와 장면을 섞지 않는다.
    - 없는 대상은 예외가 아니라 None으로 알린다. 404로 바꾸는 것은 service의 일이다. 데이터베이스가
      담을 수 없는 값(32비트 정수를 넘는 번호, U+0000이 든 책 ID)도 데이터베이스의 오류를 올리지
      않고 None이다(ADR-054).
    - 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def inspect_books(self) -> list[InspectedBookEntry]:
        """책을 모두 처음 적재한 순서로 돌려준다. 책이 없으면 빈 목록이다."""
        ...

    async def inspect_book(self, book_id: str) -> InspectedBook | None:
        """책 한 권의 정보와 버전의 목록(version_no의 내림차순). 그런 책이 없으면 None이다."""
        ...

    async def inspect_version(self, book_id: str, version_no: int) -> InspectedVersion | None:
        """버전 하나의 요약. 그런 책이 없거나 그 책에 version_no의 버전이 없으면 None이다."""
        ...

    async def inspect_chapter(
        self, book_id: str, version_no: int, chapter_no: int
    ) -> InspectedChapter | None:
        """버전의 챕터 하나의 본문과 그 챕터에 걸친 장면.

        그런 책이 없거나, 그 책에 version_no의 버전이 없거나, 그 버전에 chapter_no의 챕터가 없으면
        None이다. 장면이 걸치지 않은 챕터는 None이 아니라 scenes가 빈 튜플인 값이다. 본문은
        저장된 chapters.content의 paragraphs 그대로이며 다시 나누지 않는다(ADR-012).
        """
        ...


# --- 관리자용 곡 조회 (ADR-063, ADR-066) ------------------------------------------------

# 곡 목록의 순서. "id"는 곡 ID의 오름차순, "recent"는 마지막으로 적재한 시각(tracks.updated_at)의
# 내림차순이며 시각이 같으면 곡 ID의 오름차순이다(docs/API.md 4.12절).
TrackSort = Literal["id", "recent"]


@dataclass(frozen=True)
class InspectedTrackEntry:
    """관리자용 곡 목록의 항목 하나.

    곡 정보(제목, 아티스트, 길이, 라이선스, is_excluded, 두 시각)는 tracks의 값이다(ADR-060).
    current_version_no는 is_current인 버전의 번호이고, version_count는 저장된 버전의 수다.
    segment_count는 최신 버전(is_current인 버전)의 구간 수이며, 옛 버전의 구간은 세지 않는다.
    created_at은 처음 적재한 시각, updated_at은 마지막으로 적재한 시각이며 시간대가 있다.
    """

    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    is_excluded: bool
    current_version_no: int
    version_count: int
    segment_count: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InspectedTrackPage:
    """곡 목록의 한 쪽.

    total_count는 찾을 말에 맞는 곡 전체의 수이고, 찾을 말이 없으면 적재된 곡 전체의 수다. limit과
    offset의 영향을 받지 않으며, offset이 이 수 이상이면 tracks는 빈 튜플이고 수는 그대로다. 다만
    데이터베이스가 담을 수 없는 값을 받은 경우는 TrackInspector의 docstring을 따른다.
    """

    total_count: int
    tracks: tuple[InspectedTrackEntry, ...]


@dataclass(frozen=True)
class InspectedTrackVersionEntry:
    """곡의 버전 하나. created_at은 그 버전을 적재한 시각, segment_count는 그 버전의 구간 수다."""

    version_no: int
    is_current: bool
    created_at: datetime
    segment_count: int


@dataclass(frozen=True)
class InspectedTrack:
    """곡 하나의 정보와 버전의 목록. versions는 version_no의 내림차순이다.

    곡 정보는 tracks의 값이다(ADR-060). storage_key는 오브젝트 저장소 안의 음원 키이며, 조회
    service가 이 키로 서명된 주소를 발급한다(ADR-063). is_current인 버전은 versions에 하나뿐이다.
    """

    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str
    is_excluded: bool
    created_at: datetime
    updated_at: datetime
    versions: tuple[InspectedTrackVersionEntry, ...]


@dataclass(frozen=True)
class InspectedSegmentModel:
    """그 버전의 구간 벡터가 저장된 모델 하나.

    segment_count는 그 버전에서 이 모델의 벡터가 저장된 구간의 수다. 벡터의 값은 담지 않는다
    (ADR-063).
    """

    name: str
    dim: int
    segment_count: int


@dataclass(frozen=True)
class InspectedSegment:
    """저장된 구간 하나. 벡터의 값은 담지 않는다(ADR-063).

    - external_id는 묶음의 구간 ID(track_segments.external_id)다. 데이터베이스의
      track_segments.id(UUID)가 아니다.
    - start_ms와 end_ms는 저장된 값 그대로다.
    - 평가 라벨 네 값은 저장되지 않았으면 None이다. 빈 목록이나 0으로 바꾸지 않는다(ADR-041).
      valence와 arousal은 저장한 값 그대로이며, 32비트 실수를 64비트로 넓힌 표기가 아니다
      (ADR-053).
    - embedding_models는 이 구간의 벡터가 저장된 모델의 이름이며 이름의 오름차순이다.
    """

    external_id: str
    start_ms: int
    end_ms: int
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    embedding_models: tuple[str, ...]


@dataclass(frozen=True)
class InspectedTrackVersion:
    """곡의 버전 하나와 그 버전의 구간.

    - is_current와 created_at은 그 버전(track_versions)의 값이다. segment_count는 그 버전의 구간
      수이며 segments의 길이와 같다.
    - embedding_models에는 그 버전의 구간에 벡터가 하나라도 저장된 모델만 이름의 오름차순으로 든다.
    - segments는 start_ms의 오름차순이고, 같으면 external_id의 순서다.
    - 구간이 없는 버전은 None이 아니라 segments와 embedding_models가 빈 튜플인 값이다.
    """

    track_id: str
    version_no: int
    is_current: bool
    created_at: datetime
    segment_count: int
    embedding_models: tuple[InspectedSegmentModel, ...]
    segments: tuple[InspectedSegment, ...]


class TrackInspector(Protocol):
    """관리자용 곡 조회 service(app/admin/tracks_service.py)가 적재된 곡을 읽는 곳(ADR-066).

    app/music/repository.py의 저장소가 MusicStore와 함께 구조적으로 만족하며,
    app/admin/tracks_router.py가 그 의존성 함수로 넣는다(ADR-033). 그래서 메서드의 이름은
    MusicStore의 것과 겹치지 않는다.

    - 옛 버전을 포함해 모든 버전을 읽는다(ADR-063). 곡 정보(제목, 아티스트, 길이, 라이선스, 저작자
      표기, 음원 키, is_excluded, 두 시각)는 어느 버전을 조회하든 tracks의 값이다(ADR-060).
    - 순서: 목록은 sort가 "id"면 곡 ID의 오름차순, "recent"면 updated_at의 내림차순이며 같으면 곡
      ID의 오름차순이다. 어느 순서든 쪽을 넘겨도 곡이 빠지거나 두 번 나오지 않는다. 버전은
      version_no의 내림차순, 구간은 start_ms의 오름차순이고 같으면 external_id의 순서, 임베딩
      모델의 이름은 오름차순이다.
    - 찾을 말(query): None이면 조건이 없다. 있으면 곡 ID가 그 말로 시작하거나, 제목에 그 말이
      들어 있거나, 아티스트에 그 말이 들어 있는 곡이다. 곡 ID는 앞에서부터만 견준다. 영문의
      대소문자를 가리지 않고, "%", "_", "\\"는 패턴으로 해석하지 않고 그 글자 그대로 찾는다. 곡
      ID에 "_"가 들어 있기 때문이다.
    - limit, offset, sort, query의 형식은 경로가 검사한다. 이 포트는 받은 값으로 읽기만 한다.
    - 벡터의 값과 구간의 UUID를 읽지 않으며, 어느 레코드에도 없다. 벡터에 관해 읽는 것은 어느 구간에
      어느 모델의 행이 있는지뿐이다(ADR-063).
    - 다른 곡의 버전, 같은 곡의 다른 버전의 구간을 섞지 않는다.
    - 없는 대상은 예외가 아니라 None으로 알린다. 404로 바꾸는 것은 service의 일이다. 데이터베이스가
      담을 수 없는 값(32비트 정수를 넘는 버전 번호, U+0000이나 짝이 없는 서로게이트가 든 곡 ID나
      찾을 말)도 데이터베이스의 오류를 올리지 않고 None이나 빈 쪽(total_count 0, tracks는 빈
      튜플)이다. 64비트 정수를 넘는 offset도 오류를 올리지 않으며, total_count는 그대로이고
      tracks만 빈 튜플이다(ADR-054).
    - 곡이나 구간의 수와 상관없이 정해진 수의 문장으로 읽는다.
    - 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def inspect_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage:
        """찾을 말에 맞는 곡을 sort의 순서로 offset개 건너뛰고 limit개까지 돌려준다.

        total_count는 찾을 말에 맞는 곡 전체의 수다. 곡마다 최신 버전의 번호, 버전의 수, 최신
        버전의 구간 수를 담는다. 구간이 없는 곡과 is_excluded인 곡도 목록에 든다. 곡이 없으면
        total_count가 0이고 tracks가 빈 튜플이다.
        """
        ...

    async def inspect_track(self, track_id: str) -> InspectedTrack | None:
        """곡 하나의 정보와 버전의 목록(version_no의 내림차순). 그런 곡이 없으면 None이다.

        버전마다 그 버전의 구간 수를 담는다.
        """
        ...

    async def inspect_track_version(
        self, track_id: str, version_no: int
    ) -> InspectedTrackVersion | None:
        """버전 하나와 그 버전의 구간.

        그런 곡이 없거나 그 곡에 version_no의 버전이 없으면 None이다. 구간이 없는 버전은 None이
        아니다.
        """
        ...


# --- 위치 알림 (ADR-070, ADR-071, ADR-072, ADR-075) ---------------------------------------


@dataclass(frozen=True)
class SceneSpan:
    """보이는 범위와 겹치는 장면 하나.

    id는 데이터베이스의 장면 ID(scenes.id)다. 묶음의 장면 ID(external_id)가 아니다. 범위는 저장된
    값 그대로이며 챕터의 범위로 자르지 않는다. mentioned_tracks는 묶음에 적힌 순서 그대로이고,
    곡마다 쌍(refs)을 함께 담는다. 언급된 곡이 없으면 빈 튜플이다(ADR-068, ADR-075).
    """

    id: UUID
    start_sentence_idx: int
    end_sentence_idx: int
    mentioned_tracks: tuple[MentionedTrack, ...]


@dataclass(frozen=True)
class ChapterScenes:
    """책의 최신 버전에서 챕터 하나의 문장 범위와, 받은 범위와 겹치는 그 버전의 장면.

    첫 문장 인덱스와 마지막 문장 인덱스는 챕터의 양 끝 문장이며 둘 다 챕터에 든다. service는 이
    범위로 받은 범위가 챕터 안에 있는지를 가린다. scenes는 start_sentence_idx의 오름차순이고, 같으면
    장면 ID의 순서다. 겹치는 장면이 없으면 빈 튜플이다.
    """

    first_sentence_idx: int
    last_sentence_idx: int
    scenes: tuple[SceneSpan, ...]


class SceneReader(Protocol):
    """위치 알림 service(app/recommendation/service.py)가 장면을 읽는 곳(ADR-070, ADR-072).

    app/books/repository.py의 BooksRepository가 BookStore, BookReader, BookInspector,
    ReadingProgressStore와 함께 구조적으로 만족하고, app/recommendation/router.py가 그 의존성 함수로
    넣는다(ADR-033, ADR-070). 그래서 메서드의 이름은 그 네 포트의 것과 겹치지 않는다.

    - 언제나 is_current인 버전에서만 챕터와 장면을 찾는다. 옛 버전의 장면과 다른 책의 장면은 나오지
      않는다(ADR-072).
    - 장면이 받은 범위와 겹친다는 것은 장면의 start_sentence_idx가 받은 last_sentence_idx 이하이고,
      장면의 end_sentence_idx가 받은 first_sentence_idx 이상이라는 뜻이다. 한 문장만 겹쳐도 겹치는
      것이고, 맞닿기만 한 장면은 겹치지 않는다.
    - 받은 범위가 그 챕터 안에 있는지, 순서가 뒤바뀌었는지는 검사하지 않는다. 그것은 돌려받은
      챕터의 범위로 service가 가린다. 장면을 챕터의 범위로 다시 자르지도 않는다.
    - 데이터베이스가 담을 수 없는 값을 받아도 데이터베이스의 오류를 올리지 않는다(ADR-054). U+0000이
      든 책 ID와 32비트 정수를 넘는 챕터 번호는 None이다. 32비트나 64비트 정수를 넘는 문장
      인덱스는 오류 없이 챕터의 범위를 돌려주며, 그때의 scenes의 내용은 정하지 않는다(service가 범위
      위반으로 끝내므로 쓰이지 않는다).
    - 두 기능은 각각 SQL 한 문장으로 읽는다. 장면의 수와 상관없이 같다.
    - 읽기만 한다. 데이터베이스에 쓰지 않는다. 사용자 ID를 받지 않는다.
    """

    async def find_scenes(
        self, book_id: str, chapter_no: int, first_sentence_idx: int, last_sentence_idx: int
    ) -> ChapterScenes | None:
        """그 책의 최신 버전에서 chapter_no의 챕터의 문장 범위와, 받은 범위와 겹치는 장면.

        그런 책이 없거나 그 책의 최신 버전에 chapter_no의 챕터가 없으면 None이다. 겹치는 장면이
        없으면 None이 아니라 scenes가 빈 튜플인 값이다. scenes는 start_sentence_idx의
        오름차순이고, 같으면 장면 ID의 순서다. 언급된 곡은 묶음에 적힌 순서 그대로이며 쌍(refs)을
        함께 담는다.
        """
        ...

    async def get_scene_vector(
        self, scene_id: UUID, embedding_model_id: int
    ) -> Sequence[float] | None:
        """그 장면에 저장된 그 모델의 벡터. 없으면 None이다.

        없는 장면, 다른 모델의 벡터만 있는 장면이 모두 None이다. 다른 모델의 벡터를 대신 돌려주지
        않는다. 벡터는 저장된 값 그대로이며 이미 길이가 1이다(ADR-045).
        """
        ...


@dataclass(frozen=True)
class SegmentMatch:
    """벡터 검색이 찾은 구간 하나와 그 구간이 든 곡의 정보.

    - 곡의 정보(곡 ID, 제목, 아티스트, 길이, 라이선스, 저작자 표기)는 tracks의 값이다. audio_key는
      그 곡의 음원 키(tracks.storage_key)이며, service가 이 키로 서명된 주소를 발급한다(ADR-062).
    - segment_id는 데이터베이스의 구간 ID(track_segments.id)다. 묶음의 구간 ID(external_id)가
      아니다. start_ms와 end_ms는 저장된 값 그대로다.
    - similarity는 장면의 벡터와 구간의 벡터의 코사인 유사도, 곧 1 − 코사인 거리다. 1에 가까울수록
      가깝다(ADR-071).
    """

    track_id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    audio_key: str
    segment_id: UUID
    start_ms: int
    end_ms: int
    similarity: float


class VectorSearch(Protocol):
    """위치 알림 service(app/recommendation/service.py)가 장면의 벡터와 가까운 구간을 찾는 곳.

    app/music/repository.py의 MusicRepository가 MusicStore, TrackInspector와 함께 구조적으로
    만족하고, app/recommendation/router.py가 그 의존성 함수로 넣는다(ADR-070). 그래서 메서드의
    이름은 그 두 포트의 것과 겹치지 않는다. app/adapters/에 벡터 검색의 어댑터를 두지 않는다.

    - 대상은 곡마다 현재 버전(is_current)의 구간 가운데 그 모델의 벡터가 있는 것이다. is_excluded인
      곡의 구간, 옛 버전의 구간, 다른 모델의 벡터만 있는 구간은 나오지 않는다(ADR-060, D-62).
    - 코사인 거리가 가까운 순서로 k개까지 돌려준다. 거리가 같으면 구간 ID(track_segments.id)의
      순서다. 그래서 같은 입력에는 언제나 같은 결과다. 조건에 맞는 구간이 k개보다 적으면 있는
      만큼, 하나도 없으면 빈 목록이다. 벡터 인덱스 없이 모든 구간과 정확하게 비교한다(ADR-019).
    - 한 곡에서 나온 여러 구간이 함께 나올 수 있으며 걸러 내지 않는다(ARCHITECTURE.md 4절).
    - 곡의 정보는 검색과 같은 문장으로 읽는다. 검색은 k와 구간의 수에 상관없이 SQL 한 문장이다.
    - 사용자 ID를 받지 않는다. 좋아요와 싫어요는 후보를 고르는 데 쓰지 않으므로 검색은 두 상태를
      읽지 않는다(D-75). 후보의 표시는 ReactionStateReader가 따로 읽는다.
    - 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def search_segments(
        self, vector: Sequence[float], embedding_model_id: int, k: int
    ) -> list[SegmentMatch]:
        """vector와 코사인 거리가 가까운 순서로, 그 모델의 벡터가 있는 구간을 k개까지 돌려준다.

        k는 1 이상의 값으로 부른다(설정 RECOMMENDATION_TOP_K가 지킨다). vector는 그 모델의
        벡터이며, 차원이 그 모델의 것과 같다.
        """
        ...


@dataclass(frozen=True)
class DesignatedCandidate:
    """선곡 기록으로 저장할 지정 곡 후보 하나(selection_reason이 designated인 행).

    refs는 그 곡을 스트리밍 서비스에서 가리키는 쌍이며 하나 이상이다. 쌍이 없는 곡은 후보가 되지
    않으므로, 부르는 쪽이 빈 refs로 만들지 않는다. 쌍을 선곡 기록의 열로 옮기는 일은 저장소가
    등록표(app/core/streaming.py)로 한다. 이 레코드는 서비스의 이름이 붙은 필드를 알지 못한다
    (ADR-069, ADR-075).
    """

    refs: tuple[StreamingTrackRef, ...]


@dataclass(frozen=True)
class EmbeddingCandidate:
    """선곡 기록으로 저장할 임베딩 후보 하나(selection_reason이 embedding인 행).

    track_id와 segment_id는 벡터 검색이 찾은 곡 ID와 데이터베이스의 구간 ID이고, similarity는
    그 구간과 장면의 코사인 유사도다(ADR-071).
    """

    track_id: str
    segment_id: UUID
    similarity: float


# 선곡 기록으로 저장할 후보 하나. 뽑힌 이유(selection_reason)의 두 갈래와 같다(ADR-071).
CandidateToStore = DesignatedCandidate | EmbeddingCandidate


class RecommendationStore(Protocol):
    """위치 알림 service(app/recommendation/service.py)가 선곡 기록을 다루는 곳(ADR-070, ADR-071).

    app/recommendation/repository.py의 RecommendationRepository가 구조적으로 만족하고,
    app/recommendation/router.py가 그 의존성 함수로 넣는다(ADR-033, ADR-070). 커밋하지 않는다.
    트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다(ADR-072).
    """

    async def find_embedding_model_id(self, name: str) -> int | None:
        """그 이름의 임베딩 모델의 ID. 등록되어 있지 않으면 None이다.

        부를 때마다 저장소에서 읽는다. 읽은 값을 담아 두지 않는다(ADR-043).
        """
        ...

    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]:
        """받은 후보들을 한 후보 목록의 선곡 기록으로 저장하고, 선곡 ID를 받은 순서대로 돌려준다.

        - rank_idx는 받은 순서대로 0부터이고, 한 번의 호출로 저장한 행은 같은 candidate_list_id를
          가진다. 선곡 ID, candidate_list_id, rank_idx는 저장소가 만든다.
        - 모든 행에 embedding_model_id를 남긴다. 지정 곡의 행에도 남긴다(ADR-071).
        - DesignatedCandidate는 쌍을, EmbeddingCandidate는 곡과 구간과 유사도를 남긴다.
        - 빈 목록을 받으면 아무것도 저장하지 않고 빈 목록을 돌려준다.
        """
        ...

    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None:
        """선곡 ID와 사용자가 모두 맞는 선곡 기록의 장면 ID. 그런 기록이 없으면 None이다.

        없는 선곡 ID와 다른 사용자의 선곡 ID는 구별되지 않으며 둘 다 None이다(ADR-072). 그 기록의
        장면이 옛 버전의 장면이어도 그 장면 ID를 그대로 돌려준다.
        """
        ...


# --- 반응 기록 (ADR-077, ADR-078) ------------------------------------------------------

# 반응의 종류. API.md 4.8절의 여섯 값이며, 요청 형식과 playback_events.type의 CHECK가 같은 값을
# 쓴다. 일시정지와 다시 재생은 반응이 아니다(D-46).
ReactionType = Literal["started", "completed", "liked", "unliked", "disliked", "undisliked"]


@dataclass(frozen=True)
class ReactionTarget:
    """선곡 기록 하나가 가리키는 반응의 대상. 뽑힌 이유로 정해진다(API.md 4.8절의 "대상" 표).

    - 임베딩 후보의 기록이면 track_id와 segment_id가 있고 refs가 빈 튜플이다. 좋아요는 곡
      (track_id)에, 싫어요는 구간(segment_id)에 단다.
    - 지정 곡 후보의 기록이면 refs가 그 곡의 쌍들(등록표의 순서)이고 track_id와 segment_id가
      None이다. 좋아요와 싫어요를 모두 쌍에 단다(D-74).
    - 선곡 기록의 서비스 열이 등록표의 형식에 맞지 않으면 그 열은 쌍이 없는 것으로 읽으므로, 셋이
      모두 없는 대상도 있다(ADR-078). 상태를 바꾸는 기능은 이 대상을 받아도 오류를 올리지 않는다.
    - 장면과 뽑힌 이유를 담지 않는다. 상태는 장면과 관계없다(D-74). 서비스의 이름이 붙은 필드를
      알지 못한다(ADR-075).
    """

    track_id: str | None  # 우리 곡의 ID(tracks.id). 좋아요의 대상
    segment_id: UUID | None  # 우리 구간의 ID(track_segments.id). 싫어요의 대상
    refs: tuple[StreamingTrackRef, ...]  # 지정 곡의 쌍들. 좋아요와 싫어요의 대상


class ReactionTargetReader(Protocol):
    """반응 기록 service(app/playback/service.py)가 반응의 대상을 찾는 곳(ADR-077, ADR-078).

    app/recommendation/repository.py의 RecommendationRepository가 RecommendationStore와 함께
    구조적으로 만족하고, app/playback/router.py가 그 의존성 함수로 넣는다(ADR-078). 그래서 메서드의
    이름이 RecommendationStore의 것과 겹치지 않는다.

    - 선곡 기록의 서비스 열은 등록표(app/core/streaming.py)로 쌍으로 바꾼다. recommendations를 읽는
      저장소는 이 저장소 하나다(ADR-078).
    - SQL 한 문장으로 읽고, 행을 잠그지 않는다. 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def find_reaction_target(
        self, recommendation_id: UUID, user_id: UUID
    ) -> ReactionTarget | None:
        """선곡 ID와 사용자가 모두 맞는 선곡 기록의 대상. 그런 기록이 없으면 None이다.

        없는 선곡 ID와 다른 사용자의 선곡 ID는 구별되지 않으며 둘 다 None이다(ADR-077). 서비스 열이
        등록표의 형식에 맞지 않는 기록은 None이 아니라 그 열의 쌍이 없는 대상이며, 예외를 올리지
        않는다(ADR-078).
        """
        ...


class ReactionStore(Protocol):
    """반응 기록 service(app/playback/service.py)가 반응과 상태를 쓰는 곳(ADR-077, ADR-078).

    app/playback/repository.py의 PlaybackRepository가 ReactionStateReader와 함께 구조적으로
    만족하고, app/playback/router.py가 그 의존성 함수로 넣는다(ADR-078). 그래서 메서드의 이름이
    ReactionStateReader의 것과 겹치지 않는다.

    - 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정하므로, 같은 요청에서 부른
      기능들은 함께 저장되거나 함께 저장되지 않는다(ADR-072, ADR-078).
    - 상태의 네 기능은 각각 SQL 한 문장이다. 넣을 때는 INSERT … ON CONFLICT DO NOTHING, 지울 때는
      DELETE이며, 행이 있는지 먼저 읽지 않는다(ADR-077). 쌍이 여럿이면 쌍마다 한 행이지만 그래도 한
      문장이다. 넣거나 지울 행이 없는 대상(곡이나 구간도 쌍도 없음)을 받으면 문장을 보내지 않고
      아무것도 바꾸지 않는다(ADR-078).
    - 상태의 네 기능은 그 사용자의 그 대상의 행만 다룬다. 다른 사용자의 행과 다른 대상의 행을
      건드리지 않는다.
    - recommendations를 읽지 않는다(ADR-078).
    """

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None:
        """playback_events에 행 하나를 더한다.

        INSERT 한 문장이며, 선곡 기록이 있는지 먼저 읽지 않는다(대상을 찾은 뒤에 부른다). 같은
        반응을 두 번 받으면 두 행이다. 이 테이블의 행을 고치거나 지우는 기능은 없다(ADR-077).
        """
        ...

    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 곡(track_id)과 쌍마다 그 사용자의 likes 행을 넣는다.

        이미 있으면 그대로 둔다. segment_id는 보지 않는다.
        """
        ...

    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 곡과 쌍의 그 사용자의 likes 행을 지운다.

        없으면 아무것도 하지 않는다. segment_id는 보지 않는다.
        """
        ...

    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 구간(segment_id)과 쌍마다 그 사용자의 dislikes 행을 넣는다.

        이미 있으면 그대로 둔다. track_id는 보지 않는다(ADR-022).
        """
        ...

    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 구간과 쌍의 그 사용자의 dislikes 행을 지운다.

        없으면 아무것도 하지 않는다. track_id는 보지 않는다.
        """
        ...


@dataclass(frozen=True)
class ReactionStates:
    """상태를 읽은 결과(ADR-077, ADR-078).

    받은 곡, 구간, 쌍 가운데 그 사용자가 좋아요한 곡과 쌍, 싫어요한 구간과 쌍이다. 좋아요한 쌍과
    싫어요한 쌍은 따로 담는다. 기본값은 모두 빈 집합이다.
    """

    liked_track_ids: frozenset[str] = frozenset()
    liked_refs: frozenset[StreamingTrackRef] = frozenset()
    disliked_segment_ids: frozenset[UUID] = frozenset()
    disliked_refs: frozenset[StreamingTrackRef] = frozenset()


class ReactionStateReader(Protocol):
    """위치 알림 service(app/recommendation/service.py)가 후보의 liked와 disliked를 채울 때 상태를
    읽는 곳(ADR-077, ADR-078).

    app/playback/repository.py의 PlaybackRepository가 ReactionStore와 함께 구조적으로 만족하고,
    app/recommendation/router.py가 그 의존성 함수로 넣는다(ADR-078). 그래서 메서드의 이름이
    ReactionStore의 것과 겹치지 않는다.

    - 받은 곡, 구간, 쌍 가운데 그 사용자의 상태가 있는 것만 돌려준다. 받지 않은 것과 다른 사용자의
      상태는 돌려주지 않는다. 좋아요한 쌍과 싫어요한 쌍을 섞지 않는다.
    - 네 가지를 SQL 한 문장으로 함께 읽는다. 문장의 수는 받은 값의 수와 상관없다. 받은 셋이 모두
      비어 있으면 문장을 보내지 않고 빈 ReactionStates()를 돌려준다.
    - 장면을 받지 않는다. 상태는 장면과 관계없다(D-74).
    - 읽기만 한다. 데이터베이스에 쓰지 않는다.
    """

    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates:
        """그 사용자가 받은 곡 가운데 좋아요한 것, 받은 구간 가운데 싫어요한 것, 받은 쌍 가운데
        좋아요한 것과 싫어요한 것.

        같은 값을 여러 번 받아도 된다. 상태가 하나도 없으면 빈 ReactionStates()다.
        """
        ...


# --- Spotify 연결 (ADR-073, ADR-075) ---------------------------------------------------
#
# 네 예외는 서로 상속하지 않고 모두 Exception을 바로 상속한다. Spotify 연결의 service가 "그 연결을
# 더는 받지 않는다"(연결을 지운다)와 "일반 실패"(연결을 그대로 둔다)를 타입으로 가르므로, 한쪽이
# 다른 쪽의 하위 클래스이면 잡는 순서에 따라 연결이 잘못 지워지거나 남는다.
#
# 네 예외의 메시지에는 원인만 적는다. access token, refresh token, 인가 코드, client secret, 암호화
# 키, 암호문, 응답의 본문을 넣지 않는다. 메시지가 로그와 오류 응답에 남을 수 있기 때문이다.


class SpotifyError(Exception):
    """Spotify와의 통신이나 응답의 일반 실패.

    시간 초과, 연결 실패, 오류 응답, 해석할 수 없는 응답이 모두 이것이다. 부르는 쪽은 연결을
    그대로 둔다. 어댑터는 httpx의 예외를 그대로 올리지 않고 이것으로 바꾼다(ADR-073).
    """


class SpotifyGrantRevokedError(Exception):
    """Spotify가 그 refresh token을 더는 받지 않는다(invalid_grant).

    refresh token으로 access token을 받을 때에만 난다. 부르는 쪽은 그 연결을 지운다. 상태 코드만
    보고 가르지 않으며, 그 밖의 실패는 SpotifyError다(ADR-073).
    """


class SpotifyNotConfiguredError(Exception):
    """설정값이 없거나 맞지 않아 Spotify 연결을 쓸 수 없다.

    메시지에는 문제가 된 설정값의 이름만 넣고 값은 넣지 않는다(ADR-073).
    """


class TokenDecryptError(Exception):
    """복호화할 수 없는 값이다. 다른 키로 만든 값이거나 깨진 값이다.

    어댑터는 암호화 도구의 예외를 그대로 올리지 않고 이것으로 바꾼다. 메시지에 받은 값을 넣지
    않는다(ADR-073).
    """


@dataclass(frozen=True)
class SpotifyTokens:
    """인가 코드를 바꿔 받은 토큰과 사용자가 동의한 권한.

    scope는 Spotify가 응답한 권한이며 공백으로 나눈 문자열이다. 백엔드가 요청한 권한이 아니다.
    토큰은 repr에 드러나지 않는다. 레코드가 로그나 예외의 문구에 찍혀도 값이 남지 않게 하기
    위해서다. 같음의 비교에는 토큰도 든다.
    """

    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    scope: str


@dataclass(frozen=True)
class SpotifyAccessToken:
    """refresh token으로 받은 access token과 그 유효 시간(초).

    refresh_token은 Spotify가 새 refresh token을 함께 주었을 때에만 그 값이고, 주지 않았으면
    None이다. 없을 때 옛 값을 담지 않는다. 토큰은 repr에 드러나지 않는다.
    """

    access_token: str = field(repr=False)
    expires_in_seconds: int
    refresh_token: str | None = field(repr=False)


class SpotifyProvider(Protocol):
    """Spotify의 계정 서비스와 통신하는 바깥 서비스(docs/ARCHITECTURE.md 8절, ADR-073).

    app/adapters/spotify.py의 어댑터가 구조적으로 만족하며, create_app()이 app/core/spotify.py의
    set_spotify_provider_factory로 넣는다. 부르는 쪽은 get_spotify_provider로 받는다.

    - 이름과 기능은 Spotify가 하는 일 그대로다. 서비스의 이름을 받는 매개변수나 다른 스트리밍
      서비스와 함께 쓸 공통 상위 인터페이스를 두지 않는다(ADR-075).
    - 곡을 재생하거나 검색하는 기능, 프로필을 돌려주는 기능이 없다. 백엔드는 Spotify의 재생 API와
      검색 API를 부르지 않는다(ADR-073).
    - 설정이 맞지 않을 때의 구현체는 다섯 기능 모두 SpotifyNotConfiguredError를 던진다.
    """

    def ensure_configured(self) -> None:
        """쓸 수 있는 상태인지 확인한다. 네트워크에 요청하지 않는다.

        쓸 수 있으면 아무 일도 하지 않고, 설정값이 비어 있거나 맞지 않으면
        SpotifyNotConfiguredError를 던진다.
        """
        ...

    def authorization_url(self, *, state: str) -> str:
        """state를 붙인 Spotify 동의 화면의 주소.

        네트워크에 요청하지 않으며, 주소에 client secret을 담지 않는다.
        """
        ...

    async def exchange_code(self, code: str) -> SpotifyTokens:
        """인가 코드를 access token, refresh token, 동의한 권한으로 바꾼다.

        셋 가운데 하나라도 응답에 없으면 실패다. 통신의 실패, 오류 응답, 해석할 수 없는 응답은 모두
        SpotifyError다. 이 기능은 SpotifyGrantRevokedError를 던지지 않는다.
        """
        ...

    async def is_registered(self, access_token: str) -> bool:
        """그 access token의 계정이 이 앱에 등록되어 있으면 True, 등록되어 있지 않으면 False다.

        그 밖의 응답과 통신의 실패는 SpotifyError다. Spotify가 준 프로필의 내용은 돌려주지도
        남기지도 않는다.
        """
        ...

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        """refresh token으로 access token과 유효 시간(초)을 받는다.

        Spotify가 새 refresh token을 함께 주었으면 refresh_token에 담고, 주지 않았으면 None이다.
        받은 값을 버리지 않고, 없을 때 옛 값을 새 값인 것처럼 담지 않는다. Spotify가 그 refresh
        token을 더는 받지 않는다고 답하면 SpotifyGrantRevokedError, 그 밖의 실패는 SpotifyError다.
        """
        ...


class TokenCipher(Protocol):
    """토큰을 암호화하고 복호화하는 도구(docs/ARCHITECTURE.md 8절, ADR-073, ADR-075).

    app/adapters/token_cipher.py의 어댑터가 구조적으로 만족하며, create_app()이
    app/core/spotify.py의 set_token_cipher_factory로 넣는다. 부르는 쪽은 get_token_cipher로 받는다.

    - 서비스를 모른다. 문자열을 받아 문자열을 돌려주며, 이름과 시그니처에 서비스의 이름이 없다.
      스트리밍 서비스들이 함께 쓰는 도구이기 때문이다(ADR-075).
    - 두 기능 모두 동기 함수이고 네트워크에 요청하지 않는다.
    - 설정이 맞지 않을 때의 구현체는 두 기능 모두 SpotifyNotConfiguredError를 던진다.
    """

    def encrypt(self, plaintext: str) -> str:
        """평문을 암호문으로 바꾼다. 암호문은 평문을 담고 있지 않다."""
        ...

    def decrypt(self, ciphertext: str) -> str:
        """암호문을 평문으로 되돌린다.

        다른 키로 만든 값이나 깨진 값이면 TokenDecryptError를 던진다.
        """
        ...


@dataclass(frozen=True)
class SpotifyConnection:
    """사용자 한 명의 Spotify 연결(spotify_connections의 행 하나).

    refresh_token_encrypted는 TokenCipher로 암호화한 refresh token이고, scope는 사용자가 동의한
    권한이다. 암호문도 repr에 드러나지 않는다.
    """

    refresh_token_encrypted: str = field(repr=False)
    scope: str


class SpotifyConnectionStore(Protocol):
    """Spotify 연결의 service(app/spotify/service.py)가 연결을 저장하는 곳(ADR-033, ADR-073).

    app/spotify/repository.py의 저장소가 구조적으로 만족하고, app/spotify/router.py가 그 의존성
    함수로 넣는다.

    - 받고 돌려주는 토큰은 암호문뿐이다. 기능이 받는 것은 사용자의 ID, 암호문, 권한뿐이며, 평문의
      토큰이나 서비스의 이름을 받는 인자가 없다. 그래서 평문의 토큰을 데이터베이스에 넘기는 코드를
      쓸 수 없다(ADR-073, ADR-075).
    - access token, 만료 시각, Spotify의 프로필을 다루는 기능이 없고, 연결 여부만 조회하는 기능도
      없다. 읽는 길은 잠그고 읽는 기능 하나다(ADR-073).
    - 네 기능은 커밋하지 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다.
    """

    async def lock_connection(self, user_id: UUID) -> SpotifyConnection | None:
        """그 사용자의 연결 한 줄을 잠그고 읽는다(SELECT … FOR UPDATE).

        다른 트랜잭션이 그 줄을 잠그고 있으면 끝날 때까지 기다린 뒤, 그때 저장되어 있는 값을
        돌려준다. 연결이 없으면 기다리지 않고 None이다. 잠금은 트랜잭션이 끝날 때 풀린다.
        """
        ...

    async def upsert_connection(
        self, user_id: UUID, *, refresh_token_encrypted: str, scope: str
    ) -> None:
        """그 사용자의 연결을 넣거나, 이미 있으면 암호문, 권한, updated_at을 바꾼다.

        created_at은 그대로 둔다. 사용자마다 한 줄을 지킨다.
        """
        ...

    async def update_refresh_token(self, user_id: UUID, refresh_token_encrypted: str) -> None:
        """그 사용자의 연결의 암호문과 updated_at만 바꾼다. 권한은 그대로 둔다."""
        ...

    async def delete_connection(self, user_id: UUID) -> None:
        """그 사용자의 연결만 지운다. 연결이 없어도 오류를 내지 않는다."""
        ...
