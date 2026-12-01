"""읽은 책 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 5절, ADR-044, ADR-045, ADR-048).

BundleReader가 읽은 묶음(ReadBundle)을 받아 규격에 맞는지 검사하고, 맞으면 저장할 책(BookToStore)을
돌려준다. 어긋난 곳은 모두 모아 오류 목록으로 돌려준다. 검사의 순서는 E3 문서 S3.3의 그림과 같다.

1. 종류와 버전. 책 묶음이 아니거나 받는 규격 버전 번호가 아니면 manifest.json의 오류 하나로 끝낸다.
2. manifest.json. 필수 필드와 타입, book.id의 형식, 등록된 임베딩 모델과의 대조, files의 짝.
3. sentences.jsonl. 필수 필드와 타입, idx가 0부터 빠짐없이 이어지는가.
4. 챕터. chapter_no와 first_sentence_idx의 순서와 범위. 챕터의 오류는 manifest.json의 오류다.
5. scenes.jsonl. 필수 필드와 타입, id의 중복, 범위, 겹침, 평가 라벨, mentioned_tracks.
6. 벡터 파일(모델마다). id가 있는 장면을 가리키는가, 한 장면에 행이 하나인가, 모든 장면에 벡터가
   있는가, 값이 모두 실수이고 그 수가 차원과 같은가, NaN과 무한대가 없고 길이가 0이 아닌가.
7. 정규화. 길이가 1에서 NORM_TOLERANCE를 넘게 벗어난 벡터만 길이로 나누고 파일별로 센다.

검사하면서 규격에 없는 필드를 파일별로 모으고(ignored_fields), 오류가 없으면 챕터의 본문을
docs/API.md 4.6절의 paragraphs 모양으로 조립한다(ADR-016).

지키는 것:

- 순수 함수다. 데이터베이스, 파일, 네트워크, 시각, 난수, 설정을 쓰지 않고, 받은 묶음을 바꾸지
  않는다. 같은 입력에는 오류의 순서까지 같은 결과를 낸다. 그래서 출력의 순서를 집합의 순서에
  맡기지 않는다.
- app/의 모듈 가운데 app/core/ports.py만 import한다(ADR-048).
- 받는 규격 버전 번호는 인자로만 받고 코드에 적지 않는다(ADR-049).
- 1번에서 끝나는 경우만 빼고 오류를 모두 모으며, 수를 자르지 않는다(ADR-044).
- 한 곳이 어긋나서 검사할 수 없게 된 항목은 건너뛴다. 고칠 곳 하나가 오류 하나로 보이게 하기
  위해서다. 어댑터가 읽지 못한 줄과 파일(ReadBundle.errors)도 같다.
- reason에는 어긋난 필드의 이름과 받은 값을 적는다. 문장의 본문과 캡션은 적지 않으며, 받은 값의
  문자열은 앞부분만 적는다. 벡터 파일의 오류에는 문제가 된 장면의 ID를 적는다.
- 규격에 없는 필드는 오류가 아니다. 그 이름만 모으고 값은 결과의 책에 담지 않는다(ADR-044).
- 저장하는 문자열에 U+0000이나 짝이 없는 서로게이트가 있으면 그 자리의 오류로 낸다. 데이터베이스가
  저장하지 못하는 글자라서, 통과시키면 저장하다가 위치 없는 500이 되기 때문이다. 짝이 없는
  서로게이트는 UTF-8로 나타낼 수도 없다(docs/AI_CONTRACT.md 2절).
- 벡터의 길이는 표준 라이브러리의 math로 계산하고, 받은 값의 정밀도를 그대로 둔다. 32비트 실수로
  반올림하는 것은 저장할 때 데이터베이스의 일이다(ADR-045, ADR-046).
"""

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeGuard, cast

from app.core.ports import (
    BookToStore,
    BundleError,
    ChapterToStore,
    EmbeddingModelInfo,
    JsonLine,
    MentionedTrack,
    ReadBundle,
    SceneToStore,
    VectorRow,
)

MANIFEST_FILE = "manifest.json"
BOOK_BUNDLE_TYPE = "book"
# 책의 ID는 영소문자와 숫자의 낱말을 하이픈 하나로 잇고 64자 이하다(docs/AI_CONTRACT.md 4.1절).
# fullmatch로 쓴다. `$`는 끝의 줄바꿈 하나를 받아 주기 때문이다.
BOOK_ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BOOK_ID_MAX_LENGTH = 64
# 장면의 ID는 UTF-8로 이 바이트 수 이하다(docs/AI_CONTRACT.md 4.3절, ADR-050). scenes의 유니크
# 인덱스가 받는 키의 한계(압축 뒤 약 2.7KB)보다 충분히 작다.
SCENE_ID_MAX_BYTES = 200
# gems에 쓸 수 있는 아홉 값(docs/AI_CONTRACT.md 2절). 안내 문구에는 이 순서로 적는다.
GEMS_DIMENSIONS = (
    "wonder",
    "transcendence",
    "tenderness",
    "nostalgia",
    "peacefulness",
    "power",
    "joyful_activation",
    "tension",
    "sadness",
)
_GEMS = frozenset(GEMS_DIMENSIONS)
# 벡터의 길이가 1에서 이만큼 넘게 벗어나면 정규화한다. 이만큼 이하로 벗어난 벡터는 받은 값 그대로
# 둔다(docs/AI_CONTRACT.md 2절, ADR-045).
NORM_TOLERANCE = 0.001

# 규격에 있는 필드(docs/AI_CONTRACT.md 4절). 이 밖의 필드는 무시한 필드로 모은다(ADR-044).
# files.embeddings의 키는 모델의 이름이지 필드가 아니므로 견주지 않는다.
_MANIFEST_FIELDS = frozenset(
    {"bundle_type", "schema_version_no", "created_at", "book", "embedding_models", "files"}
)
_BOOK_FIELDS = frozenset({"id", "title", "author", "language", "chapters"})
_CHAPTER_FIELDS = frozenset({"chapter_no", "title", "first_sentence_idx"})
_MODEL_FIELDS = frozenset({"name", "dim"})
_FILES_FIELDS = frozenset({"sentences", "scenes", "embeddings"})
_SENTENCE_FIELDS = frozenset({"idx", "is_paragraph_start", "text"})
_SCENE_FIELDS = frozenset(
    {
        "id",
        "start_sentence_idx",
        "end_sentence_idx",
        "caption",
        "valence",
        "arousal",
        "tags",
        "gems",
        "mentioned_tracks",
    }
)
_TRACK_FIELDS = frozenset({"title", "artist"})

# 데이터베이스가 저장하지 못하는 글자. U+0000은 text와 JSONB에 담기지 않고, 짝이 없는 서로게이트는
# UTF-8로 인코딩되지 않는다. JSON의 \u0000이나 \ud800 같은 이스케이프로 묶음에 들어올 수 있다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# reason에 받은 값을 적을 때 문자열은 이 글자 수까지, 목록의 값은 이 개수까지만 적는다.
_SHOWN_CHARS = 40
_SHOWN_ITEMS = 5

# 필드가 없는 것과 null로 적은 것을 가르는 표시.
_MISSING = object()

Report = Callable[[str], None]


@dataclass(frozen=True)
class IgnoredField:
    """규격에 없어서 읽지 않은 필드 하나(docs/API.md 4.9절의 ignored_fields의 항목)."""

    file: str
    field: str


@dataclass(frozen=True)
class NormalizedEmbeddings:
    """길이가 1이 아니어서 정규화한 벡터가 있는 파일 하나와 그 수(normalized_embeddings의 항목)."""

    file: str
    count: int


@dataclass(frozen=True)
class BookValidation:
    """검증의 결과.

    - book은 저장할 책이다. 이 로직이 찾은 오류나 읽기의 오류(ReadBundle.errors)가 하나라도 있으면
      None이다. 장면의 벡터는 정규화를 마친 값이다.
    - errors는 이 로직이 찾은 오류다. 읽기의 오류는 넣지 않는다. 합치는 것은 부르는 쪽의 일이다.
    - ignored_fields는 규격에 없는 필드이며, 파일마다 같은 필드는 한 번만 담는다.
    - normalized_embeddings는 정규화한 벡터가 있는 벡터 파일과 그 수다. 수가 0인 파일은 담지 않는다.
    - ignored_fields와 normalized_embeddings는 오류가 있어도 찾은 만큼 담는다. 오류가 있는 벡터는
      정규화한 수에 세지 않는다. 순서는 같은 입력에 언제나 같다.
    - stopped는 종류나 버전을 받을 수 없어 1번에서 끝났는지다. 참이면 errors는 manifest.json의 오류
      하나이고 나머지 파일은 검사하지 않았다. 그 파일의 읽기 오류도 응답하지 않는다(E3 S3.3).
    """

    book: BookToStore | None
    errors: tuple[BundleError, ...]
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]
    stopped: bool = False


def validate_book_bundle(
    bundle: ReadBundle,
    *,
    registered_models: Sequence[EmbeddingModelInfo],
    accepted_schema_version_no: int,
) -> BookValidation:
    """읽은 책 묶음을 검증한다. 부르는 쪽은 bundle.manifest_read가 참일 때에만 부른다.

    registered_models는 등록된 임베딩 모델이며, 이름과 차원을 글자 그대로 견준다(ADR-043).
    accepted_schema_version_no는 받는 책 묶음의 규격 버전 번호다(ADR-049).
    """
    stop = _kind_or_version_error(bundle.manifest, accepted_schema_version_no)
    if stop is not None:
        return BookValidation(
            book=None, errors=(stop,), ignored_fields=(), normalized_embeddings=(), stopped=True
        )
    checker = _BookChecker(bundle, registered_models)
    book = checker.check(cast("Mapping[str, object]", bundle.manifest))
    errors = tuple(checker.errors)
    return BookValidation(
        book=None if errors or bundle.errors else book,
        errors=errors,
        ignored_fields=checker.ignored_fields(),
        normalized_embeddings=checker.normalized_embeddings(),
    )


def _kind_or_version_error(manifest: object, accepted: int) -> BundleError | None:
    """manifest.json으로 책 묶음과 받는 규격 버전 번호임을 확인할 수 없으면 그 오류 하나."""

    def stop(reason: str) -> BundleError:
        return BundleError(file=MANIFEST_FILE, reason=reason)

    if not isinstance(manifest, dict):
        return stop(f"manifest.json의 값이 객체가 아닙니다(받은 값: {_show(manifest)}).")
    bundle_type = manifest.get("bundle_type", _MISSING)
    if bundle_type is _MISSING:
        return stop("필수 필드 bundle_type이 없습니다. 이 경로는 책 묶음(book)만 받습니다.")
    if bundle_type != BOOK_BUNDLE_TYPE:
        return stop(
            f"받을 수 없는 bundle_type({_show(bundle_type)})입니다. "
            "이 경로는 책 묶음(book)만 받습니다."
        )
    version = manifest.get("schema_version_no", _MISSING)
    if version is _MISSING:
        return stop(f"필수 필드 schema_version_no가 없습니다. 받는 번호는 {accepted}입니다.")
    if not _is_integer(version):
        return stop(
            f"schema_version_no의 타입이 맞지 않습니다(기대: 정수, 받은 값: {_show(version)}). "
            f"받는 번호는 {accepted}입니다."
        )
    if version != accepted:
        return stop(
            f"받을 수 없는 schema_version_no({_show(version)})입니다. 받는 번호는 {accepted}입니다."
        )
    return None


@dataclass(frozen=True)
class _BookInfo:
    id: str
    title: str
    author: str | None
    language: str


@dataclass(frozen=True)
class _ModelList:
    """manifest.json의 embedding_models를 읽은 것.

    - accepted: 등록된 모델과 이름과 차원이 맞는 모델. 이름에서 차원으로 가며 적힌 순서다.
    - named: 이름을 읽을 수 있는 모델의 이름. 두 번 적힌 이름은 한 번이다.
    - unregistered: named 가운데 등록되지 않은 이름. 있는지만 보므로 집합이다.
    - complete: 목록을 읽었고, 비어 있지 않으며, 모든 항목의 이름을 읽었다. 거짓이면
      files.embeddings와의 짝을 보지 않는다. 짝이 안 맞는 것이 embedding_models의 그 문제 때문일 수
      있기 때문이다.
    """

    accepted: Mapping[str, int]
    named: Sequence[str]
    unregistered: frozenset[str]
    complete: bool


@dataclass(frozen=True)
class _ModelFile:
    """검사할 벡터 파일 하나.

    dim은 값의 수를 견줄 차원이다. 모델이 등록된 것과 이름과 차원이 맞을 때에만 있다. 등록되지
    않았거나, 차원이 등록된 값과 다르거나, 차원을 읽을 수 없어 manifest.json의 오류가 난 모델은
    None이며, 그 벡터 파일의 값의 수를 견주지 않는다. 그 오류에서 따라 나오는 오류이기 때문이다.
    """

    file: str
    dim: int | None


@dataclass(frozen=True)
class _Files:
    """manifest.json의 files를 읽은 것. 어느 파일인지 알 수 없으면 None이다.

    models는 embedding_models에서 이름을 읽은 모델 가운데 files.embeddings에 파일 이름이 문자열로
    적힌 것이다. 모델의 이름에서 검사할 벡터 파일로 가며, embedding_models에 적힌 순서다.
    """

    sentences: str | None
    scenes: str | None
    models: Mapping[str, _ModelFile]


@dataclass(frozen=True)
class _Sentence:
    starts_paragraph: bool
    text: str


@dataclass(frozen=True)
class _Sentences:
    """문장 파일을 검사한 결과.

    - last_idx: 마지막 문장 인덱스. 알 수 없으면 None이다.
    - lines: 모든 줄을 읽었고 오류가 없을 때의 문장. n번째 항목이 문장 인덱스 n이다. 아니면
      None이다.
    """

    last_idx: int | None
    lines: Sequence[_Sentence] | None


@dataclass(frozen=True)
class _ChapterRange:
    """맞는 챕터 하나. first와 last는 챕터의 양 끝 문장이며 둘 다 챕터에 든다."""

    chapter_no: int
    title: str
    first: int
    last: int


@dataclass(frozen=True)
class _SceneIds:
    """장면 파일에서 읽은 장면의 ID. 벡터 파일이 가리키는 장면을 견주는 데 쓴다.

    - known: id를 읽은 장면의 ID. 처음 나온 줄의 순서이며 한 번씩이다. 이 장면들에 벡터가 없다는
      것은 complete와 관계없이 견준다. 다른 줄의 ID를 몰라도 판정할 수 있기 때문이다.
    - complete: 장면 파일의 모든 줄을 읽었고 모든 줄의 id를 문자열로 읽었으며 그 문자열에 저장할 수
      없는 글자가 없다. 거짓이면 장면의 ID를 다 알 수 없으므로 "없는 장면을 가리킨다"를 견주지
      않는다.
    - repeated: 두 줄 이상에 나온 ID. 겹친 줄의 장면이 원래 어느 ID였는지 알 수 없으므로, 있으면
      "없는 장면을 가리킨다"를 견주지 않고, 그 ID의 행이 여럿인 것도 오류로 내지 않는다.
    - too_long: SCENE_ID_MAX_BYTES를 넘는 ID. 그 줄의 오류이므로 known에 넣지 않지만, 읽은 ID이므로
      complete를 거짓으로 만들지 않는다. 벡터 파일의 그 ID의 행은 "없는 장면을 가리킨다"가 아니다.
      벡터 파일에 그 ID의 행이 없으면, 그 장면을 다른 ID로 가리켰을 수 있으므로 "없는 장면을
      가리킨다"를 견주지 않는다.
    """

    known: Sequence[str]
    complete: bool
    repeated: frozenset[str]
    too_long: frozenset[str]


_UNKNOWN_SCENE_IDS = _SceneIds(known=(), complete=False, repeated=frozenset(), too_long=frozenset())


@dataclass(frozen=True)
class _VectorFileCheck:
    """벡터 파일 하나를 검사한 결과.

    vectors는 오류가 없는 벡터를 장면 ID에서 정규화를 마친 값으로 담는다. normalized는 그 가운데
    정규화한 벡터의 수다.
    """

    vectors: Mapping[str, Sequence[float]]
    normalized: int


@dataclass(frozen=True)
class _Range:
    """범위가 맞는 장면 하나. 겹침 검사에 쓴다."""

    start: int
    end: int
    line_no: int
    scene_id: str | None


@dataclass(frozen=True)
class _Scene:
    id: str
    start: int
    end: int
    caption: str
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    mentioned_tracks: tuple[MentionedTrack, ...]


@dataclass(frozen=True)
class _SceneCheck:
    """장면 파일을 검사한 결과. scenes는 모든 줄을 읽었고 모든 장면이 맞을 때에만 있다."""

    scenes: Sequence[_Scene] | None
    ids: _SceneIds


class _BookChecker:
    """종류와 버전을 통과한 책 묶음 하나를 검사한다.

    찾은 오류를 errors에 찾은 순서대로 모은다. 규격에 없는 필드와 파일별로 정규화한 벡터의 수도
    찾은 순서대로 모은다. 순서를 집합에 맡기지 않으므로 같은 입력에는 언제나 같은 순서다.
    """

    def __init__(self, bundle: ReadBundle, registered_models: Sequence[EmbeddingModelInfo]) -> None:
        self._bundle = bundle
        self._registered = {model.name: model.dim for model in registered_models}
        # 어댑터가 오류를 올린 파일. 읽지 못한 파일마다 읽기 오류 전체를 훑지 않도록 한 번 모은다.
        self._files_with_read_errors = frozenset(error.file for error in bundle.errors)
        self.errors: list[BundleError] = []
        # 값은 쓰지 않는다. 처음 넣은 순서를 지키며 겹치는 것을 한 번만 담으려고 dict를 쓴다.
        self._ignored: dict[IgnoredField, None] = {}
        self._normalized: dict[str, int] = {}

    def ignored_fields(self) -> tuple[IgnoredField, ...]:
        return tuple(self._ignored)

    def normalized_embeddings(self) -> tuple[NormalizedEmbeddings, ...]:
        return tuple(
            NormalizedEmbeddings(file=file, count=count)
            for file, count in self._normalized.items()
            if count > 0
        )

    def _reporter(self, file: str, line_no: int | None = None) -> Report:
        def report(reason: str) -> None:
            self.errors.append(BundleError(file=file, reason=reason, line_no=line_no))

        return report

    def check(self, manifest: Mapping[str, object]) -> BookToStore | None:
        """묶음 전체를 검사하고, 모든 부분을 읽었으면 책을 돌려준다.

        오류가 있는지는 errors로 본다. 오류가 있어도 책을 돌려줄 수 있으므로 부르는 쪽이 가른다.
        """
        report = self._reporter(MANIFEST_FILE)
        self._note_manifest_ignored(manifest)
        _required(manifest, "created_at", "created_at", _STRING, report)
        book, raw_chapters = self._check_book(manifest, report)
        models = self._check_embedding_models(manifest, report)
        files = self._check_files(manifest, models, report)

        sentences = (
            _Sentences(last_idx=None, lines=None)
            if files.sentences is None
            else self._check_sentences(files.sentences)
        )
        chapters = (
            None
            if raw_chapters is None
            else self._check_chapters(raw_chapters, sentences.last_idx, report)
        )
        scene_check = (
            _SceneCheck(scenes=None, ids=_UNKNOWN_SCENE_IDS)
            if files.scenes is None
            else self._check_scenes(files.scenes, sentences.last_idx)
        )
        embeddings = self._check_vectors(files.models, scene_check.ids)

        scenes = scene_check.scenes
        if (
            book is None
            or chapters is None
            or sentences.lines is None
            or scenes is None
            or embeddings is None
        ):
            return None
        return BookToStore(
            id=book.id,
            title=book.title,
            author=book.author,
            language=book.language,
            chapters=tuple(
                ChapterToStore(
                    chapter_no=chapter.chapter_no,
                    title=chapter.title,
                    first_sentence_idx=chapter.first,
                    last_sentence_idx=chapter.last,
                    content=_chapter_content(sentences.lines, chapter.first, chapter.last),
                )
                for chapter in chapters
            ),
            scenes=tuple(
                SceneToStore(
                    external_id=scene.id,
                    start_sentence_idx=scene.start,
                    end_sentence_idx=scene.end,
                    caption=scene.caption,
                    valence=scene.valence,
                    arousal=scene.arousal,
                    tags=scene.tags,
                    gems=scene.gems,
                    mentioned_tracks=scene.mentioned_tracks,
                    embeddings={
                        model: vectors[scene.id]
                        for model, vectors in embeddings.items()
                        if scene.id in vectors
                    },
                )
                for scene in scenes
            ),
        )

    # --- manifest.json ------------------------------------------------------------------

    def _check_book(
        self, manifest: Mapping[str, object], report: Report
    ) -> tuple[_BookInfo | None, list[object] | None]:
        """book의 필드를 검사한다. 챕터의 목록은 문장을 본 뒤에 검사하도록 그대로 돌려준다."""
        book = _required_object(manifest, "book", "book", report)
        if book is None:
            return None, None
        errors_before = len(self.errors)
        book_id = _required_str(book, "id", "book.id", report)
        if book_id is not None:
            _check_book_id(book_id, report)
        title = _required_text(book, "title", "book.title", report)
        author = book.get("author")
        if author is not None and not isinstance(author, str):
            report(_type_mismatch("book.author", "문자열 또는 null", author))
            author = None
        elif author is not None:
            author = _storable(author, "book.author", report)
        language = _required_text(book, "language", "book.language", report)
        chapters = _required_list(book, "chapters", "book.chapters", report)
        if chapters is not None and not chapters:
            report("book.chapters가 빈 목록입니다. 챕터를 하나 이상 적어야 합니다.")
            chapters = None
        if len(self.errors) > errors_before or book_id is None or title is None or language is None:
            return None, chapters
        return _BookInfo(id=book_id, title=title, author=author, language=language), chapters

    def _check_embedding_models(self, manifest: Mapping[str, object], report: Report) -> _ModelList:
        items = _required_list(manifest, "embedding_models", "embedding_models", report)
        if items is None:
            return _ModelList(accepted={}, named=[], unregistered=frozenset(), complete=False)
        if not items:
            report(
                "embedding_models가 빈 목록입니다. "
                "모든 장면에 벡터가 있어야 하므로 모델을 하나 이상 적어야 합니다."
            )
            return _ModelList(accepted={}, named=[], unregistered=frozenset(), complete=False)
        accepted: dict[str, int] = {}
        named: dict[str, None] = {}
        unregistered: set[str] = set()
        complete = True
        for position, item in enumerate(items):
            path = f"embedding_models.{position}"
            model = _as_object(item, path, report)
            if model is None:
                complete = False
                continue
            name = _required_str(model, "name", f"{path}.name", report)
            dim = _required_int(model, "dim", f"{path}.dim", report)
            if name is None:
                complete = False
                continue
            if name in named:
                report(f"임베딩 모델({_show(name)})을 embedding_models에 두 번 적었습니다.")
                continue
            named[name] = None
            registered_dim = self._registered.get(name)
            if registered_dim is None:
                report(f"등록되지 않은 임베딩 모델({_show(name)})입니다.")
                unregistered.add(name)
            elif dim is not None and dim != registered_dim:
                report(
                    f"임베딩 모델({_show(name)})의 dim({dim})이 "
                    f"등록된 차원({registered_dim})과 다릅니다."
                )
            elif dim is not None:
                accepted[name] = dim
        return _ModelList(
            accepted=accepted,
            named=list(named),
            unregistered=frozenset(unregistered),
            complete=complete,
        )

    def _check_files(
        self, manifest: Mapping[str, object], models: _ModelList, report: Report
    ) -> _Files:
        files = _required_object(manifest, "files", "files", report)
        if files is None:
            return _Files(sentences=None, scenes=None, models={})
        sentences = _required_str(files, "sentences", "files.sentences", report)
        scenes = _required_str(files, "scenes", "files.scenes", report)
        embeddings = _required_object(files, "embeddings", "files.embeddings", report)
        model_files: dict[str, _ModelFile] = {}
        if embeddings is None:
            return _Files(sentences=sentences, scenes=scenes, models=model_files)
        for name in models.named:
            # 짝은 embedding_models를 다 읽었을 때에만 견준다. 그리고 등록되지 않은 이름은 대개
            # 이름을 잘못 적은 것이므로, 그 이름의 파일이 없다는 오류를 따로 내지 않는다.
            pairs_checked = models.complete and name not in models.unregistered
            file_name = embeddings.get(name, _MISSING)
            if file_name is _MISSING:
                if pairs_checked:
                    report(f"files.embeddings에 임베딩 모델({_show(name)})의 벡터 파일이 없습니다.")
            elif not isinstance(file_name, str):
                if pairs_checked:
                    report(_type_mismatch(f"files.embeddings의 {_show(name)}", "문자열", file_name))
            else:
                # manifest.json의 오류가 난 모델의 벡터 파일도 값은 검사한다. 차원만 견주지 않는다.
                model_files[name] = _ModelFile(file=file_name, dim=models.accepted.get(name))
        if models.complete:
            # 이름의 수에 비례하는 시간에 끝내도록 집합으로 찾는다. 목록에서 찾으면 제곱이 된다.
            named = frozenset(models.named)
            for name in embeddings:
                if name not in named:
                    report(
                        f"files.embeddings에 embedding_models에 없는 임베딩 모델({_show(name)})이 "
                        "있습니다."
                    )
        return _Files(sentences=sentences, scenes=scenes, models=model_files)

    # --- 문장 ---------------------------------------------------------------------------

    def _check_sentences(self, name: str) -> _Sentences:
        """문장 파일을 검사하고 마지막 문장 인덱스와, 오류가 없으면 문장들을 돌려준다.

        idx는 0부터 앞 문장에 1씩 더한 값이어야 한다. 따라 나오는 오류를 만들지 않도록:

        - idx를 읽을 수 없는 줄과 어댑터가 읽지 못한 줄은 기대한 인덱스를 가진 것으로 친다.
        - 이어지지 않는 줄을 만나면, 다음 줄은 그 줄을 기대한 인덱스로 쳐도(값을 잘못 적은 경우)
          그 줄의 값대로 쳐도(앞에서 줄이 빠지거나 겹친 경우) 이어지는 것으로 받는다.
        """
        lines = self._read_lines(name)
        if lines is None:
            return _Sentences(last_idx=None, lines=None)
        unread = self._unread_line_nos(name)
        if not lines and not unread:
            self._reporter(name)(
                "문장이 하나도 없습니다. 책 묶음에는 문장이 하나 이상 있어야 합니다."
            )
            return _Sentences(last_idx=None, lines=None)
        slots: list[tuple[int, JsonLine | None]] = [(line.line_no, line) for line in lines]
        slots.extend((line_no, None) for line_no in unread)
        slots.sort(key=lambda slot: slot[0])

        errors_before = len(self.errors)
        sentences: list[_Sentence] = []
        # 바로 앞 문장의 인덱스로 볼 수 있는 값. 앞의 것이 기대한 인덱스로 친 값이다.
        previous: tuple[int, ...] = (-1,)
        for line_no, line in slots:
            idx = None
            if line is not None:
                idx, sentence = self._check_sentence_line(name, line)
                if sentence is not None:
                    sentences.append(sentence)
            if idx is None:
                previous = tuple(value + 1 for value in previous)
            elif any(idx == value + 1 for value in previous):
                previous = (idx,)
            else:
                expected = previous[0] + 1
                self._reporter(name, line_no)(
                    f"idx({idx})가 앞 문장에서 이어지지 않습니다. 기대한 인덱스는 {expected}입니다."
                )
                previous = (expected, idx)
        # 오류가 없으면 줄마다 문장이 하나씩 있고, idx가 0부터 이어지므로 n번째가 문장 n이다.
        complete = not unread and len(self.errors) == errors_before
        return _Sentences(last_idx=max(previous), lines=sentences if complete else None)

    def _check_sentence_line(
        self, name: str, line: JsonLine
    ) -> tuple[int | None, _Sentence | None]:
        """문장 한 줄의 필드를 검사한다.

        읽은 idx(읽을 수 없으면 None)와, 줄에 오류가 없으면 그 문장을 돌려준다.
        """
        report = self._reporter(name, line.line_no)
        errors_before = len(self.errors)
        sentence = _as_object(line.value, "문장", report)
        if sentence is None:
            return None, None
        self._note_ignored(name, sentence, _SENTENCE_FIELDS, "")
        idx = _required_int(sentence, "idx", "idx", report)
        starts = _required(sentence, "is_paragraph_start", "is_paragraph_start", _BOOLEAN, report)
        text = _required_text(sentence, "text", "text", report)
        if len(self.errors) > errors_before or not isinstance(starts, bool) or text is None:
            return idx, None
        return idx, _Sentence(starts_paragraph=starts, text=text)

    # --- 챕터 ---------------------------------------------------------------------------

    def _check_chapters(
        self, items: list[object], last_sentence_idx: int | None, report: Report
    ) -> list[_ChapterRange] | None:
        """챕터를 검사한다. 마지막 문장 인덱스를 모르면 그것을 넘는지 보지 않는다.

        모든 챕터가 맞고 마지막 문장 인덱스를 알면 챕터마다의 범위를 돌려준다.

        chapter_no는 목록의 위치로 견준다. first_sentence_idx는 첫 챕터가 0이고, 뒤의 챕터는 앞의
        맞는 챕터보다 커야 한다. 첫 챕터는 값이 틀리거나 읽을 수 없어도 0으로 치고, 틀린 챕터는
        뒤의 챕터를 견주는 데 쓰지 않는다.
        """
        records: list[tuple[int, str, int]] = []
        previous = 0
        for position, item in enumerate(items):
            path = f"book.chapters.{position}"
            errors_before = len(self.errors)
            chapter = _as_object(item, path, report)
            if chapter is None:
                continue
            chapter_no = _required_int(chapter, "chapter_no", f"{path}.chapter_no", report)
            title = _required_text(chapter, "title", f"{path}.title", report)
            first = _required_int(
                chapter, "first_sentence_idx", f"{path}.first_sentence_idx", report
            )
            if chapter_no is not None and chapter_no != position + 1:
                report(
                    f"{path}.chapter_no({chapter_no})가 기대한 번호({position + 1})와 다릅니다. "
                    "chapter_no는 1부터 1씩 커져야 합니다."
                )
            if first is not None:
                if position == 0:
                    if first != 0:
                        report(
                            f"{path}.first_sentence_idx({first})가 0이 아닙니다. "
                            "첫 챕터는 문장 0에서 시작합니다."
                        )
                elif first <= previous:
                    report(
                        f"{path}.first_sentence_idx({first})가 "
                        f"앞 챕터의 first_sentence_idx({previous})보다 크지 않습니다."
                    )
                elif last_sentence_idx is not None and first > last_sentence_idx:
                    report(
                        f"{path}.first_sentence_idx({first})가 "
                        f"마지막 문장 인덱스({last_sentence_idx})보다 큽니다."
                    )
                else:
                    previous = first
            if (
                len(self.errors) == errors_before
                and chapter_no is not None
                and title is not None
                and first is not None
            ):
                records.append((chapter_no, title, first))
        if len(records) != len(items) or last_sentence_idx is None:
            return None
        chapters: list[_ChapterRange] = []
        for position, (chapter_no, title, first) in enumerate(records):
            last = (
                records[position + 1][2] - 1 if position + 1 < len(records) else last_sentence_idx
            )
            chapters.append(
                _ChapterRange(chapter_no=chapter_no, title=title, first=first, last=last)
            )
        return chapters

    # --- 장면 ---------------------------------------------------------------------------

    def _check_scenes(self, name: str, last_sentence_idx: int | None) -> _SceneCheck:
        """장면 파일을 검사한다.

        읽은 장면의 ID와, 모든 줄을 읽었고 모든 장면이 맞으면 장면의 목록을 돌려준다. 장면이 하나도
        없으면 그 오류만 내고 장면의 ID를 모르는 것으로 친다. 벡터마다 "없는 장면을 가리킨다"는
        오류를 따라 내지 않기 위해서다.
        """
        lines = self._read_lines(name)
        if lines is None:
            return _SceneCheck(scenes=None, ids=_UNKNOWN_SCENE_IDS)
        unread = self._unread_line_nos(name)
        if not lines and not unread:
            self._reporter(name)(
                "장면이 하나도 없습니다. 책 묶음에는 장면이 하나 이상 있어야 합니다."
            )
            return _SceneCheck(scenes=None, ids=_UNKNOWN_SCENE_IDS)
        ids = _scene_ids(lines, has_unread_lines=bool(unread))
        scenes: list[_Scene] = []
        ranges: list[_Range] = []
        first_line_of: dict[str, int] = {}
        for line in sorted(lines, key=lambda line: line.line_no):
            scene = self._check_scene_line(name, line, last_sentence_idx, first_line_of, ranges)
            if scene is not None:
                scenes.append(scene)
        self._check_overlaps(name, ranges)
        if len(scenes) != len(lines) or unread:
            return _SceneCheck(scenes=None, ids=ids)
        return _SceneCheck(scenes=scenes, ids=ids)

    def _check_scene_line(
        self,
        name: str,
        line: JsonLine,
        last_sentence_idx: int | None,
        first_line_of: dict[str, int],
        ranges: list[_Range],
    ) -> _Scene | None:
        """장면 한 줄을 검사한다.

        범위가 맞으면 ranges에 더하고, 처음 본 id는 first_line_of에 그 줄 번호와 함께 적는다.
        """
        report = self._reporter(name, line.line_no)
        errors_before = len(self.errors)
        scene = _as_object(line.value, "장면", report)
        if scene is None:
            return None
        self._note_ignored(name, scene, _SCENE_FIELDS, "")
        tracks = scene.get("mentioned_tracks")
        if isinstance(tracks, list):
            for track in cast("list[object]", tracks):
                if isinstance(track, dict):
                    self._note_ignored(
                        name,
                        cast("Mapping[str, object]", track),
                        _TRACK_FIELDS,
                        "mentioned_tracks.",
                    )

        scene_id = _required_text(scene, "id", "id", report)
        too_long = scene_id is not None and not _fits_scene_id_limit(scene_id)
        if scene_id is not None and too_long:
            report(
                f"id가 UTF-8로 {len(scene_id.encode()):,}바이트입니다. "
                f"장면의 id는 {SCENE_ID_MAX_BYTES}바이트 이하여야 합니다."
            )
        if scene_id is not None:
            if scene_id in first_line_of:
                report(
                    f"id({_show(scene_id)})가 "
                    f"{first_line_of[scene_id]}번째 줄의 장면과 중복됩니다. "
                    "장면의 id는 묶음 안에서 겹치지 않아야 합니다."
                )
            else:
                first_line_of[scene_id] = line.line_no
        if too_long:
            scene_id = None

        start = _required_int(scene, "start_sentence_idx", "start_sentence_idx", report)
        end = _required_int(scene, "end_sentence_idx", "end_sentence_idx", report)
        if start is not None and end is not None:
            if start > end:
                report(f"start_sentence_idx({start})가 end_sentence_idx({end})보다 큽니다.")
            elif start < 0:
                report(f"start_sentence_idx({start})가 0보다 작습니다.")
            elif last_sentence_idx is not None and end > last_sentence_idx:
                report(
                    f"end_sentence_idx({end})가 마지막 문장 인덱스({last_sentence_idx})보다 큽니다."
                )
            else:
                ranges.append(_Range(start=start, end=end, line_no=line.line_no, scene_id=scene_id))

        caption = _required_text(scene, "caption", "caption", report)
        valence = _optional_unit_interval(scene, "valence", report)
        arousal = _optional_unit_interval(scene, "arousal", report)
        tags = _optional_tags(scene, report)
        gems = _optional_gems(scene, report)
        mentioned_tracks = _mentioned_tracks(scene, report)

        if (
            len(self.errors) > errors_before
            or scene_id is None
            or start is None
            or end is None
            or caption is None
            or mentioned_tracks is None
        ):
            return None
        return _Scene(
            id=scene_id,
            start=start,
            end=end,
            caption=caption,
            valence=valence,
            arousal=arousal,
            tags=tags,
            gems=gems,
            mentioned_tracks=mentioned_tracks,
        )

    def _check_overlaps(self, name: str, ranges: list[_Range]) -> None:
        """범위가 맞는 장면끼리 겹치는지 본다. 겹친 두 장면에는 오류 하나를 낸다.

        시작이 빠른 순서로 훑으며, 겹친 장면은 그 뒤의 장면을 견주는 데 쓰지 않는다. 오류는 뒤에
        시작하는 장면의 줄에 내고 reason에 상대 장면을 적는다.
        """
        covering: _Range | None = None
        for current in sorted(ranges, key=lambda each: (each.start, each.end, each.line_no)):
            if covering is not None and current.start <= covering.end:
                partner = (
                    f"{covering.line_no}번째 줄의 장면"
                    if covering.scene_id is None
                    else f"장면 {_show(covering.scene_id)}"
                )
                self._reporter(name, current.line_no)(
                    f"장면의 범위(문장 {current.start}~{current.end})가 "
                    f"{partner}(문장 {covering.start}~{covering.end})와(과) 겹칩니다."
                )
                continue
            covering = current

    # --- 벡터 파일 ----------------------------------------------------------------------

    def _check_vectors(
        self, model_files: Mapping[str, _ModelFile], ids: _SceneIds
    ) -> dict[str, Mapping[str, Sequence[float]]] | None:
        """모델마다 벡터 파일을 검사하고 정규화한 수를 파일별로 센다.

        모든 벡터 파일을 읽었고 벡터 파일의 오류가 없으면, 모델 이름에서 장면 ID별 벡터로 가는 값을
        돌려준다. 어댑터가 읽지 못한 벡터 파일은 검사하지 않는다. 어댑터가 이미 그 오류를 올렸다.
        두 모델이 같은 파일을 가리키면 같은 차원으로는 한 번만 검사하고 한 번만 센다.
        """
        errors_before = len(self.errors)
        checked: dict[tuple[str, int | None], _VectorFileCheck | None] = {}
        embeddings: dict[str, Mapping[str, Sequence[float]]] = {}
        complete = True
        for model, target in model_files.items():
            key = (target.file, target.dim)
            if key not in checked:
                rows = self._read_vector_rows(target.file)
                result = None if rows is None else self._check_vector_file(target, rows, ids)
                checked[key] = result
                if result is not None and target.file not in self._normalized:
                    self._normalized[target.file] = result.normalized
            result = checked[key]
            if result is None:
                complete = False
                continue
            embeddings[model] = result.vectors
        if not complete or len(self.errors) > errors_before:
            return None
        return embeddings

    def _check_vector_file(
        self, target: _ModelFile, rows: Sequence[VectorRow], ids: _SceneIds
    ) -> _VectorFileCheck:
        """벡터 파일 하나를 검사한다. 오류는 file이 그 파일이고 line_no가 없다.

        따라 나오는 오류를 만들지 않도록:

        - 장면의 ID를 다 알 수 없거나(ids.complete가 거짓) 장면의 ID가 겹치면, 행이 없는 장면을
          가리키는지 견주지 않는다. 너무 긴 장면 ID(ids.too_long) 가운데 이 파일에 행이 없는 것이
          있어도 견주지 않는다. 그 장면을 다른 ID로 가리킨 행이 있을 수 있기 때문이다. 너무 긴 ID의
          행은 없는 장면을 가리키는 행이 아니다.
        - 이 파일에 id를 읽을 수 없는 행이 있으면, 벡터가 없는 장면이 있는지 견주지 않는다. 그 행이
          그 장면의 벡터일 수 있기 때문이다. 벡터가 없는지는 id를 읽은 장면(ids.known)에 대해서만
          견주므로, 장면의 ID를 다 알 수 없어도 견준다.
        - 같은 장면의 행이 여럿이면 오류 하나를 내고 앞의 행만 검사한다. 없는 장면을 가리키는 행은
          그 오류 하나만 낸다. 값의 문제는 벡터 하나에 오류 하나다.
        """
        report = self._reporter(target.file)
        counts: dict[str, int] = {}
        unreadable_ids: list[object] = []
        for row in rows:
            if isinstance(row.id, str):
                counts[row.id] = counts.get(row.id, 0) + 1
            else:
                unreadable_ids.append(row.id)
        if unreadable_ids:
            report(
                f"id 열에 문자열이 아닌 값({_show_many(unreadable_ids)})이 있습니다. "
                "id 열에는 장면의 ID를 적어야 합니다."
            )

        known = set(ids.known)
        check_targets = (
            ids.complete
            and not ids.repeated
            and all(scene_id in counts for scene_id in ids.too_long)
        )
        vectors: dict[str, list[float]] = {}
        normalized = 0
        seen: set[str] = set()
        for row in rows:
            scene_id = row.id
            if not isinstance(scene_id, str) or scene_id in seen:
                continue
            seen.add(scene_id)
            if check_targets and scene_id not in known and scene_id not in ids.too_long:
                report(
                    f"없는 장면({_show(scene_id)})을 가리키는 행이 있습니다. "
                    "장면 파일에 그 id의 장면이 없습니다."
                )
                continue
            if counts[scene_id] > 1 and scene_id not in ids.repeated:
                report(
                    f"장면 {_show(scene_id)}의 벡터가 {counts[scene_id]}개 있습니다. "
                    "장면마다 하나씩 있어야 합니다."
                )
            checked = _check_vector(scene_id, row.embedding, target.dim, report)
            if checked is not None:
                vectors[scene_id], was_normalized = checked
                if was_normalized:
                    normalized += 1

        if not unreadable_ids:
            for scene_id in ids.known:
                if scene_id not in counts:
                    report(
                        f"장면 {_show(scene_id)}의 벡터가 없습니다. "
                        "모든 장면에 모델마다 벡터가 하나씩 있어야 합니다."
                    )
        return _VectorFileCheck(vectors=vectors, normalized=normalized)

    # --- 규격에 없는 필드 ---------------------------------------------------------------

    def _note_ignored(
        self, file: str, value: Mapping[str, object], known: frozenset[str], prefix: str
    ) -> None:
        """value의 필드 가운데 known에 없는 것을 무시한 필드로 담는다. 이름은 prefix로 시작한다."""
        for key in value:
            if key not in known:
                self._ignored.setdefault(IgnoredField(file=file, field=f"{prefix}{key}"), None)

    def _note_manifest_ignored(self, manifest: Mapping[str, object]) -> None:
        """manifest.json의 객체마다 규격에 없는 필드를 담는다. 목록의 항목은 인덱스 없이 적는다."""
        self._note_ignored(MANIFEST_FILE, manifest, _MANIFEST_FIELDS, "")
        book = manifest.get("book")
        if isinstance(book, dict):
            book = cast("Mapping[str, object]", book)
            self._note_ignored(MANIFEST_FILE, book, _BOOK_FIELDS, "book.")
            chapters = book.get("chapters")
            if isinstance(chapters, list):
                for chapter in cast("list[object]", chapters):
                    if isinstance(chapter, dict):
                        self._note_ignored(
                            MANIFEST_FILE,
                            cast("Mapping[str, object]", chapter),
                            _CHAPTER_FIELDS,
                            "book.chapters.",
                        )
        models = manifest.get("embedding_models")
        if isinstance(models, list):
            for model in cast("list[object]", models):
                if isinstance(model, dict):
                    self._note_ignored(
                        MANIFEST_FILE,
                        cast("Mapping[str, object]", model),
                        _MODEL_FIELDS,
                        "embedding_models.",
                    )
        files = manifest.get("files")
        if isinstance(files, dict):
            self._note_ignored(
                MANIFEST_FILE, cast("Mapping[str, object]", files), _FILES_FIELDS, "files."
            )

    # --- 읽은 파일 ----------------------------------------------------------------------

    def _read_lines(self, name: str) -> Sequence[JsonLine] | None:
        """manifest.json에 적힌 JSONL 파일의 줄. 어댑터가 읽지 못했으면 None이다."""
        lines = self._bundle.jsonl_files.get(name)
        if lines is None:
            self._report_if_unread_silently(name)
        return lines

    def _read_vector_rows(self, name: str) -> Sequence[VectorRow] | None:
        """manifest.json에 적힌 벡터 파일의 행. 어댑터가 읽지 못했으면 None이다."""
        rows = self._bundle.vector_files.get(name)
        if rows is None:
            self._report_if_unread_silently(name)
        return rows

    def _report_if_unread_silently(self, name: str) -> None:
        """어댑터는 읽지 못한 파일의 오류를 errors에 담는다(app/core/ports.py).

        그 약속과 달리 오류 없이 파일이 빠져 있으면 그 파일의 오류를 낸다. 오류도 책도 없는 결과나,
        벡터가 빠진 책을 돌려주지 않기 위해서다.
        """
        if name not in self._files_with_read_errors:
            self._reporter(name)("묶음에서 이 파일을 읽지 못했습니다.")

    def _unread_line_nos(self, name: str) -> list[int]:
        """어댑터가 읽지 못한 그 파일의 줄 번호. 겹치는 번호는 한 번이다."""
        line_nos: dict[int, None] = {}
        for error in self._bundle.errors:
            if error.file == name and error.line_no is not None:
                line_nos[error.line_no] = None
        return list(line_nos)


def _scene_ids(lines: Sequence[JsonLine], *, has_unread_lines: bool) -> _SceneIds:
    """장면 파일의 줄에서 장면의 ID를 읽는다. 줄의 다른 필드에 오류가 있어도 id만 본다.

    저장할 수 없는 글자가 든 ID는 읽지 못한 ID로 친다(known에 넣지 않고 complete를 거짓으로 한다).
    벡터 파일은 그 장면을 다른 ID로 가리킬 수 있으므로(Parquet의 문자열은 짝이 없는 서로게이트를
    담지 못한다), 견주면 그 ID의 오류에서 "없는 장면을 가리킨다"와 "장면에 벡터가 없다"가 따라
    나온다.

    SCENE_ID_MAX_BYTES를 넘는 ID는 too_long에 따로 둔다. Parquet에 그대로 담기는 문자열이므로,
    벡터 파일이 그 ID를 그대로 가리키면 다른 행이 없는 장면을 가리키는지 견줄 수 있다.
    """
    known: dict[str, None] = {}
    too_long: dict[str, None] = {}
    repeated: dict[str, None] = {}
    complete = not has_unread_lines
    for line in sorted(lines, key=lambda line: line.line_no):
        value = line.value
        scene_id = (
            cast("Mapping[str, object]", value).get("id") if isinstance(value, dict) else None
        )
        if not isinstance(scene_id, str) or _UNSTORABLE_CHARACTER.search(scene_id):
            complete = False
        elif scene_id in known or scene_id in too_long:
            repeated[scene_id] = None
        elif not _fits_scene_id_limit(scene_id):
            too_long[scene_id] = None
        else:
            known[scene_id] = None
    return _SceneIds(
        known=tuple(known),
        complete=complete,
        repeated=frozenset(repeated),
        too_long=frozenset(too_long),
    )


def _fits_scene_id_limit(scene_id: str) -> bool:
    """장면의 ID가 UTF-8로 SCENE_ID_MAX_BYTES 이하인가. 저장할 수 있는 글자만 든 ID에 쓴다."""
    return len(scene_id.encode()) <= SCENE_ID_MAX_BYTES


def _chapter_content(sentences: Sequence[_Sentence], first: int, last: int) -> dict[str, object]:
    """챕터의 본문. `{"paragraphs": [...]}`이며, 그 배열은 docs/API.md 4.6절 응답의 paragraphs와
    같은 모양이다(docs/ARCHITECTURE.md 6절, ADR-016).

    문단은 is_paragraph_start가 참인 문장에서 시작하고, 챕터의 첫 문장은 그 값과 관계없이 문단의
    시작이다. paragraph_idx는 챕터마다 0부터 센다. 문장에는 책 전체의 idx와 text만 담는다.
    """
    paragraphs: list[dict[str, object]] = []
    current: list[dict[str, object]] = []
    for idx in range(first, last + 1):
        sentence = sentences[idx]
        if idx == first or sentence.starts_paragraph:
            current = []
            paragraphs.append({"paragraph_idx": len(paragraphs), "sentences": current})
        current.append({"idx": idx, "text": sentence.text})
    return {"paragraphs": paragraphs}


# --- 벡터 하나의 검사와 정규화 ------------------------------------------------------------


def _check_vector(
    scene_id: str, embedding: object, dim: int | None, report: Report
) -> tuple[list[float], bool] | None:
    """벡터 하나를 검사하고 정규화한다. 문제가 있으면 오류 하나를 내고 None을 돌려준다.

    맞으면 (저장할 값, 정규화했는가)를 돌려준다. 길이가 1에서 NORM_TOLERANCE 이하로 벗어난 벡터는
    받은 값 그대로 두고, 넘게 벗어난 벡터만 길이로 나눈다. dim이 None이면 값의 수를 견주지 않는다.
    받은 목록을 바꾸지 않고 언제나 새 목록을 돌려준다.
    """
    label = f"장면 {_show(scene_id)}의 벡터"
    if isinstance(embedding, str | bytes) or not isinstance(embedding, Sequence):
        report(f"{label}가 실수의 목록이 아닙니다(받은 값: {_show(embedding)}).")
        return None
    items = cast("Sequence[object]", embedding)
    wrong = [item for item in items if not _is_number(item)]
    if wrong:
        report(f"{label}에 실수가 아닌 값({_show_many(wrong)})이 있습니다.")
        return None
    if dim is not None and len(items) != dim:
        report(f"{label}에 든 값의 수({len(items)})가 manifest.json에 적힌 차원({dim})과 다릅니다.")
        return None
    values = [_as_float(cast("int | float", item)) for item in items]
    if not all(math.isfinite(value) for value in values):
        report(f"{label}에 NaN이나 무한대가 있습니다.")
        return None
    largest = max((abs(value) for value in values), default=0.0)
    if largest == 0:
        report(f"{label}의 길이가 0입니다. 길이가 0인 벡터는 정규화할 수 없습니다.")
        return None
    if abs(math.hypot(*values) - 1) <= NORM_TOLERANCE:
        return values, False
    # 가장 큰 값으로 먼저 나눈다. 값이 아주 크거나 작아도 길이를 구하다 넘치거나 0이 되지 않는다.
    scaled = [value / largest for value in values]
    length = math.hypot(*scaled)
    return [value / length for value in scaled], True


def _as_float(value: int | float) -> float:
    """정수도 실수로 받는다. 실수로 나타낼 수 없을 만큼 큰 정수는 무한대로 친다."""
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


# --- 필드 하나의 검사 ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Kind:
    """필수 필드가 가져야 하는 값의 종류."""

    label: str
    accepts: Callable[[object], bool]


def _is_integer(value: object) -> TypeGuard[int]:
    # bool은 int의 하위 타입이다. true를 정수로 받지 않도록 먼저 거른다.
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


_STRING = _Kind("문자열", lambda value: isinstance(value, str))
_INTEGER = _Kind("정수", _is_integer)
_BOOLEAN = _Kind("true 또는 false", lambda value: isinstance(value, bool))
_OBJECT = _Kind("객체", lambda value: isinstance(value, dict))
_LIST = _Kind("목록", lambda value: isinstance(value, list))


def _type_mismatch(path: str, expected: str, value: object) -> str:
    return f"{path}의 타입이 맞지 않습니다(기대: {expected}, 받은 값: {_show(value)})."


def _required(
    container: Mapping[str, object], key: str, path: str, kind: _Kind, report: Report
) -> object:
    """필수 필드의 값. 없거나 종류가 다르면(null 포함) 오류를 내고 None을 돌려준다."""
    value = container.get(key, _MISSING)
    if value is _MISSING:
        report(f"필수 필드 {path}이(가) 없습니다.")
        return None
    if not kind.accepts(value):
        report(_type_mismatch(path, kind.label, value))
        return None
    return value


def _required_str(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> str | None:
    value = _required(container, key, path, _STRING, report)
    return value if isinstance(value, str) else None


def _required_text(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> str | None:
    """저장하는 필수 문자열. 없거나 문자열이 아니거나 저장할 수 없는 글자가 있으면 None이다."""
    value = _required_str(container, key, path, report)
    return None if value is None else _storable(value, path, report)


def _storable(value: str, path: str, report: Report) -> str | None:
    """value에 저장할 수 없는 글자가 있으면 오류를 내고 None을, 없으면 value를 돌려준다.

    reason에는 받은 값 대신 그 글자의 위치와 코드 포인트를 적는다. 문장의 본문과 캡션을 reason에
    적지 않으면서도 긴 문장에서 고칠 곳을 찾을 수 있게 하기 위해서다.
    """
    found = _UNSTORABLE_CHARACTER.search(value)
    if found is None:
        return value
    report(
        f"{path}의 {found.start() + 1}번째 글자(U+{ord(found.group()):04X})는 저장할 수 없습니다. "
        "U+0000과 짝이 없는 서로게이트는 쓸 수 없습니다."
    )
    return None


def _required_int(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> int | None:
    value = _required(container, key, path, _INTEGER, report)
    return value if _is_integer(value) else None


def _required_object(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> Mapping[str, object] | None:
    value = _required(container, key, path, _OBJECT, report)
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else None


def _required_list(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> list[object] | None:
    value = _required(container, key, path, _LIST, report)
    return cast("list[object]", value) if isinstance(value, list) else None


def _as_object(value: object, what: str, report: Report) -> Mapping[str, object] | None:
    """줄이나 목록의 항목이 객체이면 그것을, 아니면 오류를 내고 None을 돌려준다."""
    if not isinstance(value, dict):
        report(_type_mismatch(what, "객체", value))
        return None
    return cast("Mapping[str, object]", value)


def _check_book_id(book_id: str, report: Report) -> None:
    if len(book_id) > BOOK_ID_MAX_LENGTH:
        report(
            f"book.id({_show(book_id)})가 {BOOK_ID_MAX_LENGTH}자를 넘습니다"
            f"(받은 길이: {len(book_id)}자)."
        )
    elif BOOK_ID_PATTERN.fullmatch(book_id) is None:
        report(
            f"book.id({_show(book_id)})가 형식에 맞지 않습니다. 영소문자, 숫자, 하이픈만 쓰며, "
            "하이픈은 낱말 사이에 하나씩만 씁니다."
        )


def _optional_unit_interval(scene: Mapping[str, object], key: str, report: Report) -> float | None:
    """valence와 arousal. 없거나 null이면 None이고, 있으면 -1 이상 1 이하의 수여야 한다(ADR-041)."""
    value = scene.get(key)
    if value is None:
        return None
    if not _is_number(value):
        report(_type_mismatch(key, "실수 또는 null", value))
        return None
    if not -1 <= value <= 1:
        report(f"{key}({_show(value)})이(가) -1 이상 1 이하가 아닙니다.")
        return None
    return float(value)


def _optional_tags(scene: Mapping[str, object], report: Report) -> tuple[str, ...] | None:
    """tags. 없거나 null이면 None이고, 있으면 문자열이 하나 이상인 목록이어야 한다(ADR-041)."""
    items = _optional_non_empty_list(scene, "tags", report)
    if items is None:
        return None
    wrong = [item for item in items if not isinstance(item, str)]
    if wrong:
        report(f"tags에 문자열이 아닌 값({_show_many(wrong)})이 있습니다.")
        return None
    tags = cast("list[str]", items)
    stored = [_storable(tag, f"tags.{position}", report) for position, tag in enumerate(tags)]
    if None in stored:
        return None
    return tuple(tags)


def _optional_gems(scene: Mapping[str, object], report: Report) -> tuple[str, ...] | None:
    """gems. 없거나 null이면 None이다.

    있으면 아홉 값 가운데에서 겹치지 않게 하나 이상 고른 목록이어야 한다(ADR-041).
    """
    items = _optional_non_empty_list(scene, "gems", report)
    if items is None:
        return None
    not_allowed = [item for item in items if not (isinstance(item, str) and item in _GEMS)]
    counts: dict[str, int] = {}
    for item in items:
        if isinstance(item, str) and item in _GEMS:
            counts[item] = counts.get(item, 0) + 1
    repeated = [item for item, count in counts.items() if count > 1]
    if not_allowed:
        report(
            f"gems에 쓸 수 없는 값({_show_many(not_allowed)})이 있습니다. "
            f"쓸 수 있는 값은 {', '.join(GEMS_DIMENSIONS)}입니다."
        )
    if repeated:
        report(f"gems에 같은 값({_show_many(repeated)})이 두 번 이상 있습니다.")
    if not_allowed or repeated:
        return None
    return tuple(cast("list[str]", items))


def _optional_non_empty_list(
    scene: Mapping[str, object], key: str, report: Report
) -> list[object] | None:
    value = scene.get(key)
    if value is None:
        return None
    if not isinstance(value, list):
        report(_type_mismatch(key, "문자열의 목록 또는 null", value))
        return None
    if not value:
        report(f"{key}가 빈 목록입니다. 값을 적으면 하나 이상 있어야 합니다.")
        return None
    return cast("list[object]", value)


def _mentioned_tracks(
    scene: Mapping[str, object], report: Report
) -> tuple[MentionedTrack, ...] | None:
    """mentioned_tracks. 필수인 목록이며, 항목마다 비어 있지 않은 title이 있다(ADR-042)."""
    items = _required_list(scene, "mentioned_tracks", "mentioned_tracks", report)
    if items is None:
        return None
    tracks: list[MentionedTrack] = []
    for position, item in enumerate(items):
        path = f"mentioned_tracks.{position}"
        track = _as_object(item, path, report)
        if track is None:
            continue
        title = _required_text(track, "title", f"{path}.title", report)
        if title == "":
            report(f"{path}.title이 빈 문자열입니다. 곡의 제목을 적어야 합니다.")
            title = None
        artist = track.get("artist")
        if artist is not None and not isinstance(artist, str):
            report(_type_mismatch(f"{path}.artist", "문자열 또는 null", artist))
            continue
        if artist is not None and _storable(artist, f"{path}.artist", report) is None:
            continue
        if title is not None:
            tracks.append(MentionedTrack(title=title, artist=artist))
    return tuple(tracks) if len(tracks) == len(items) else None


# --- reason에 값을 적기 -------------------------------------------------------------------


def _show(value: object) -> str:
    """reason에 적을 받은 값. 문자열은 앞부분만, 객체와 목록은 종류만 적는다.

    본문과 캡션이 reason을 채우지 않게 하고, 깊게 중첩된 값을 펼치지 않기 위해서다.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        try:
            return str(value)
        except ValueError:  # 자릿수가 너무 많은 정수는 문자열로 바꿀 수 없다.
            return "자릿수가 매우 많은 정수"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        shown = value if len(value) <= _SHOWN_CHARS else value[:_SHOWN_CHARS] + "…"
        # 짝이 없는 서로게이트는 UTF-8로 응답할 수 없으므로 \ud800 같은 글자로 바꿔 적는다.
        return json.dumps(shown, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()
    if isinstance(value, dict):
        return "객체"
    if isinstance(value, list):
        return "목록"
    return type(value).__name__


def _show_many(values: Sequence[object]) -> str:
    shown = ", ".join(_show(value) for value in values[:_SHOWN_ITEMS])
    rest = len(values) - _SHOWN_ITEMS
    return shown if rest <= 0 else f"{shown} 외 {rest}개"
