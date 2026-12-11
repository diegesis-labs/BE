"""읽은 책 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 5절, ADR-044, ADR-045, ADR-048).

BundleReader가 읽은 묶음(ReadBundle)을 받아 규격에 맞는지 검사하고, 맞으면 저장할 책(BookToStore)을
돌려준다. 어긋난 곳은 모두 모아 오류 목록으로 돌려준다. 검사의 순서는 E3 문서 S3.3의 그림과 같다.

1. 종류와 버전. 책 묶음이 아니거나 받는 규격 버전 번호가 아니면 manifest.json의 오류 하나로 끝낸다.
2. manifest.json. 필수 필드와 타입, book.id의 형식, 등록된 임베딩 모델과의 대조, files의 짝.
3. sentences.jsonl. 필수 필드와 타입, idx가 0부터 빠짐없이 이어지는가.
4. 챕터. chapter_no와 first_sentence_idx의 순서와 범위. 챕터의 오류는 manifest.json의 오류다.
5. scenes.jsonl. 필수 필드와 타입, id의 중복, 범위, 겹침, 평가 라벨, mentioned_tracks(항목의
   스트리밍 서비스 곡 ID 포함).
6. 벡터 파일(모델마다). id가 있는 장면을 가리키는가, 한 장면에 행이 하나인가, 모든 장면에 벡터가
   있는가, 값이 모두 실수이고 그 수가 차원과 같은가, NaN과 무한대가 없고 길이가 0이 아닌가.
7. 정규화. 길이가 1에서 NORM_TOLERANCE를 넘게 벗어난 벡터만 길이로 나누고 파일별로 센다.

검사하면서 규격에 없는 필드를 파일별로 모으고(ignored_fields), 오류가 없으면 챕터의 본문을
docs/API.md 4.6절의 paragraphs 모양으로 조립한다(ADR-016).

음악 묶음도 함께 쓰는 검사(1번, 필드와 타입, 저장할 수 없는 글자, 평가 라벨, 임베딩 모델의 대조와
파일의 짝, 6번과 7번, 무시한 필드를 모으는 일, 읽지 못한 파일을 다루는 일)는 공통 모듈
app/admin/validation_common.py에 있고, 이 모듈은 그것을 가져다 쓴다(ADR-066). 공통 모듈이 지키는
것(순수 함수, 오류를 모으는 방법, reason에 적는 것)은 이 모듈에도 그대로 적용된다. 여기에는 책에만
있는 검사(book, 문장, 챕터, 장면의 범위와 겹침, mentioned_tracks)와 챕터 본문의 조립이 있다.

지키는 것:

- app/의 모듈 가운데 app/core/ports.py, 스트리밍 서비스의 등록표 app/core/streaming.py, 공통 모듈만
  import한다(ADR-048, ADR-066, ADR-075).
- 스트리밍 서비스의 필드 이름과 곡 ID의 형식은 등록표에만 있다. 이 모듈은 서비스의 이름, 필드의
  이름, 곡 ID의 형식을 적지 않고, 검증할 때마다 등록표의 함수(streaming_fields, read_refs)를
  부른다. 표에서 만든 값을 모듈의 상수에 담아 두지 않으므로, 표에 한 줄을 더하면 이 모듈을 고치지
  않아도 그 서비스의 필드를 받는다(ADR-075).
- 받는 규격 버전 번호는 인자로만 받고 코드에 적지 않는다(ADR-049).
- 1번에서 끝나는 경우만 빼고 오류를 모두 모으며, 수를 자르지 않는다(ADR-044).
- reason에 문장의 본문과 캡션은 적지 않는다.
- 규격에 없는 필드의 값은 결과의 책에 담지 않는다(ADR-044).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from app.admin.validation_common import (
    BOOLEAN,
    GEMS_DIMENSIONS,
    MANIFEST_FILE,
    NORM_TOLERANCE,
    STRING,
    UNKNOWN_ITEM_IDS,
    BundleChecker,
    IgnoredField,
    ItemIds,
    ModelFile,
    ModelList,
    NormalizedEmbeddings,
    Report,
    as_object,
    kind_or_version_error,
    optional_gems,
    optional_tags,
    optional_unit_interval,
    read_item_ids,
    required,
    required_int,
    required_list,
    required_object,
    required_str,
    required_text,
    show,
    spec_read_errors,
    storable,
    type_mismatch,
)
from app.core.ports import (
    BookToStore,
    BundleError,
    ChapterToStore,
    EmbeddingModelInfo,
    JsonLine,
    MentionedTrack,
    ReadBundle,
    SceneToStore,
)
from app.core.streaming import read_refs, streaming_fields

# 공통 모듈에서 옮겨 온 이름도 이 모듈에서 그대로 import할 수 있게 둔다. app/admin/service.py와
# 테스트가 이 경로로 가져다 쓴다.
__all__ = [
    "BOOK_BUNDLE_TYPE",
    "BOOK_ID_MAX_LENGTH",
    "BOOK_ID_PATTERN",
    "GEMS_DIMENSIONS",
    "MANIFEST_FILE",
    "NORM_TOLERANCE",
    "SCENE_ID_MAX_BYTES",
    "BookValidation",
    "IgnoredField",
    "NormalizedEmbeddings",
    "Report",
    "validate_book_bundle",
]

BOOK_BUNDLE_TYPE = "book"
_BOOK_BUNDLE_NAME = "책 묶음"
# 벡터 파일이 가리키는 것의 낱말. 공통 모듈의 reason에 쓰인다.
_NOUN = "장면"
# 책의 ID는 영소문자와 숫자의 낱말을 하이픈 하나로 잇고 64자 이하다(docs/AI_CONTRACT.md 4.1절).
# fullmatch로 쓴다. `$`는 끝의 줄바꿈 하나를 받아 주기 때문이다.
BOOK_ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BOOK_ID_MAX_LENGTH = 64
# 장면의 ID는 UTF-8로 이 바이트 수 이하다(docs/AI_CONTRACT.md 4.3절, ADR-050). scenes의 유니크
# 인덱스가 받는 키의 한계(압축 뒤 약 2.7KB)보다 충분히 작다.
SCENE_ID_MAX_BYTES = 200

# 규격에 있는 필드(docs/AI_CONTRACT.md 4절). 이 밖의 필드는 무시한 필드로 모은다(ADR-044).
# files.embeddings의 키는 모델의 이름이지 필드가 아니므로 견주지 않는다. embedding_models의 항목의
# 필드는 공통 모듈이 견준다.
_MANIFEST_FIELDS = frozenset(
    {"bundle_type", "schema_version_no", "created_at", "book", "embedding_models", "files"}
)
_BOOK_FIELDS = frozenset({"id", "title", "author", "language", "chapters"})
_CHAPTER_FIELDS = frozenset({"chapter_no", "title", "first_sentence_idx"})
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
# 언급된 곡의 항목에는 이 둘에 더해 등록표의 필드가 있다. 등록표의 필드는 검증할 때마다
# streaming_fields()로 읽어 더하며, 여기에 미리 합쳐 두지 않는다(ADR-075).
_TRACK_FIELDS = frozenset({"title", "artist"})


@dataclass(frozen=True)
class BookValidation:
    """검증의 결과.

    - book은 저장할 책이다. 이 로직이 찾은 오류나 read_errors가 하나라도 있으면 None이다. 장면의
      벡터는 정규화를 마친 값이다.
    - errors는 이 로직이 찾은 오류다. 읽기의 오류는 넣지 않는다. 합치는 것은 부르는 쪽의 일이다.
    - read_errors는 읽기의 오류(ReadBundle.errors) 가운데 응답할 것이다. 책 묶음의 규격에 없는
      키(예: 음악 묶음의 files.tracks)에만 적힌 파일의 오류는 뺀다(spec_read_errors). 그 키는 무시한
      필드다(docs/AI_CONTRACT.md 2절). stopped이면 빈 튜플이다.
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
    read_errors: tuple[BundleError, ...] = ()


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
    stop = kind_or_version_error(
        bundle.manifest,
        bundle_type=BOOK_BUNDLE_TYPE,
        bundle_name=_BOOK_BUNDLE_NAME,
        accepted=accepted_schema_version_no,
    )
    if stop is not None:
        return BookValidation(
            book=None, errors=(stop,), ignored_fields=(), normalized_embeddings=(), stopped=True
        )
    checker = _BookChecker(bundle, registered_models)
    book = checker.check(cast("Mapping[str, object]", bundle.manifest))
    errors = tuple(checker.errors)
    read_errors = spec_read_errors(bundle, _FILES_FIELDS)
    return BookValidation(
        book=None if errors or read_errors else book,
        errors=errors,
        ignored_fields=checker.ignored_fields(),
        normalized_embeddings=checker.normalized_embeddings(),
        read_errors=read_errors,
    )


@dataclass(frozen=True)
class _BookInfo:
    id: str
    title: str
    author: str | None
    language: str


@dataclass(frozen=True)
class _Files:
    """manifest.json의 files를 읽은 것. 어느 파일인지 알 수 없으면 None이다.

    models는 embedding_models에서 이름을 읽은 모델 가운데 files.embeddings에 파일 이름이 문자열로
    적힌 것이다. 모델의 이름에서 검사할 벡터 파일로 가며, embedding_models에 적힌 순서다.
    """

    sentences: str | None
    scenes: str | None
    models: Mapping[str, ModelFile]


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
    """장면 파일을 검사한 결과. scenes는 모든 줄을 읽었고 모든 장면이 맞을 때에만 있다.

    ids는 장면 파일에서 읽은 장면의 ID다(공통 모듈의 ItemIds). 벡터 파일이 가리키는 장면을 견주는 데
    쓴다.
    """

    scenes: Sequence[_Scene] | None
    ids: ItemIds


class _BookChecker(BundleChecker):
    """종류와 버전을 통과한 책 묶음 하나를 검사한다.

    오류, 규격에 없는 필드, 정규화한 수를 모으는 방법은 공통 모듈의 BundleChecker를 따른다.
    """

    def __init__(self, bundle: ReadBundle, registered_models: Sequence[EmbeddingModelInfo]) -> None:
        super().__init__(bundle, registered_models, noun=_NOUN)

    def check(self, manifest: Mapping[str, object]) -> BookToStore | None:
        """묶음 전체를 검사하고, 모든 부분을 읽었으면 책을 돌려준다.

        오류가 있는지는 errors로 본다. 오류가 있어도 책을 돌려줄 수 있으므로 부르는 쪽이 가른다.
        """
        report = self.reporter(MANIFEST_FILE)
        self._note_manifest_ignored(manifest)
        required(manifest, "created_at", "created_at", STRING, report)
        book, raw_chapters = self._check_book(manifest, report)
        models = self.check_embedding_models(manifest, report)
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
            _SceneCheck(scenes=None, ids=UNKNOWN_ITEM_IDS)
            if files.scenes is None
            else self._check_scenes(files.scenes, sentences.last_idx)
        )
        embeddings = self.check_vectors(files.models, scene_check.ids)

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
        book = required_object(manifest, "book", "book", report)
        if book is None:
            return None, None
        errors_before = len(self.errors)
        book_id = required_str(book, "id", "book.id", report)
        if book_id is not None:
            _check_book_id(book_id, report)
        title = required_text(book, "title", "book.title", report)
        author = book.get("author")
        if author is not None and not isinstance(author, str):
            report(type_mismatch("book.author", "문자열 또는 null", author))
            author = None
        elif author is not None:
            author = storable(author, "book.author", report)
        language = required_text(book, "language", "book.language", report)
        chapters = required_list(book, "chapters", "book.chapters", report)
        if chapters is not None and not chapters:
            report("book.chapters가 빈 목록입니다. 챕터를 하나 이상 적어야 합니다.")
            chapters = None
        if len(self.errors) > errors_before or book_id is None or title is None or language is None:
            return None, chapters
        return _BookInfo(id=book_id, title=title, author=author, language=language), chapters

    def _check_files(
        self, manifest: Mapping[str, object], models: ModelList, report: Report
    ) -> _Files:
        files = required_object(manifest, "files", "files", report)
        if files is None:
            return _Files(sentences=None, scenes=None, models={})
        sentences = required_str(files, "sentences", "files.sentences", report)
        scenes = required_str(files, "scenes", "files.scenes", report)
        model_files = self.check_embedding_files(files, models, report)
        return _Files(sentences=sentences, scenes=scenes, models=model_files)

    # --- 문장 ---------------------------------------------------------------------------

    def _check_sentences(self, name: str) -> _Sentences:
        """문장 파일을 검사하고 마지막 문장 인덱스와, 오류가 없으면 문장들을 돌려준다.

        idx는 0부터 앞 문장에 1씩 더한 값이어야 한다. 따라 나오는 오류를 만들지 않도록:

        - idx를 읽을 수 없는 줄과 어댑터가 읽지 못한 줄은 기대한 인덱스를 가진 것으로 친다.
        - 이어지지 않는 줄을 만나면, 다음 줄은 그 줄을 기대한 인덱스로 쳐도(값을 잘못 적은 경우)
          그 줄의 값대로 쳐도(앞에서 줄이 빠지거나 겹친 경우) 이어지는 것으로 받는다.
        """
        lines = self.read_lines(name)
        if lines is None:
            return _Sentences(last_idx=None, lines=None)
        unread = self.unread_line_nos(name)
        if not lines and not unread:
            self.reporter(name)(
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
                self.reporter(name, line_no)(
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
        report = self.reporter(name, line.line_no)
        errors_before = len(self.errors)
        sentence = as_object(line.value, "문장", report)
        if sentence is None:
            return None, None
        self.note_ignored(name, sentence, _SENTENCE_FIELDS, "")
        idx = required_int(sentence, "idx", "idx", report)
        starts = required(sentence, "is_paragraph_start", "is_paragraph_start", BOOLEAN, report)
        text = required_text(sentence, "text", "text", report)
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
            chapter = as_object(item, path, report)
            if chapter is None:
                continue
            chapter_no = required_int(chapter, "chapter_no", f"{path}.chapter_no", report)
            title = required_text(chapter, "title", f"{path}.title", report)
            first = required_int(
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
        lines = self.read_lines(name)
        if lines is None:
            return _SceneCheck(scenes=None, ids=UNKNOWN_ITEM_IDS)
        unread = self.unread_line_nos(name)
        if not lines and not unread:
            self.reporter(name)(
                "장면이 하나도 없습니다. 책 묶음에는 장면이 하나 이상 있어야 합니다."
            )
            return _SceneCheck(scenes=None, ids=UNKNOWN_ITEM_IDS)
        ids = read_item_ids(lines, has_unread_lines=bool(unread), max_id_bytes=SCENE_ID_MAX_BYTES)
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
        report = self.reporter(name, line.line_no)
        errors_before = len(self.errors)
        scene = as_object(line.value, "장면", report)
        if scene is None:
            return None
        self.note_ignored(name, scene, _SCENE_FIELDS, "")
        tracks = scene.get("mentioned_tracks")
        if isinstance(tracks, list):
            # 등록표의 필드는 규격에 있는 필드다. 표는 부를 때마다 읽는다(ADR-075).
            track_fields = _TRACK_FIELDS | frozenset(streaming_fields())
            for track in cast("list[object]", tracks):
                if isinstance(track, dict):
                    self.note_ignored(
                        name,
                        cast("Mapping[str, object]", track),
                        track_fields,
                        "mentioned_tracks.",
                    )

        scene_id = self.check_item_id(
            scene, line.line_no, first_line_of, report, max_id_bytes=SCENE_ID_MAX_BYTES
        )

        start = required_int(scene, "start_sentence_idx", "start_sentence_idx", report)
        end = required_int(scene, "end_sentence_idx", "end_sentence_idx", report)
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

        caption = required_text(scene, "caption", "caption", report)
        valence = optional_unit_interval(scene, "valence", report)
        arousal = optional_unit_interval(scene, "arousal", report)
        tags = optional_tags(scene, report)
        gems = optional_gems(scene, report)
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
                    else f"장면 {show(covering.scene_id)}"
                )
                self.reporter(name, current.line_no)(
                    f"장면의 범위(문장 {current.start}~{current.end})가 "
                    f"{partner}(문장 {covering.start}~{covering.end})와(과) 겹칩니다."
                )
                continue
            covering = current

    # --- 규격에 없는 필드 ---------------------------------------------------------------

    def _note_manifest_ignored(self, manifest: Mapping[str, object]) -> None:
        """manifest.json의 객체마다 규격에 없는 필드를 담는다. 목록의 항목은 인덱스 없이 적는다."""
        self.note_ignored(MANIFEST_FILE, manifest, _MANIFEST_FIELDS, "")
        book = manifest.get("book")
        if isinstance(book, dict):
            book = cast("Mapping[str, object]", book)
            self.note_ignored(MANIFEST_FILE, book, _BOOK_FIELDS, "book.")
            chapters = book.get("chapters")
            if isinstance(chapters, list):
                for chapter in cast("list[object]", chapters):
                    if isinstance(chapter, dict):
                        self.note_ignored(
                            MANIFEST_FILE,
                            cast("Mapping[str, object]", chapter),
                            _CHAPTER_FIELDS,
                            "book.chapters.",
                        )
        self.note_embedding_models_ignored(manifest)
        files = manifest.get("files")
        if isinstance(files, dict):
            self.note_ignored(
                MANIFEST_FILE, cast("Mapping[str, object]", files), _FILES_FIELDS, "files."
            )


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


# --- 필드 하나의 검사 ---------------------------------------------------------------------


def _check_book_id(book_id: str, report: Report) -> None:
    if len(book_id) > BOOK_ID_MAX_LENGTH:
        report(
            f"book.id({show(book_id)})가 {BOOK_ID_MAX_LENGTH}자를 넘습니다"
            f"(받은 길이: {len(book_id)}자)."
        )
    elif BOOK_ID_PATTERN.fullmatch(book_id) is None:
        report(
            f"book.id({show(book_id)})가 형식에 맞지 않습니다. 영소문자, 숫자, 하이픈만 쓰며, "
            "하이픈은 낱말 사이에 하나씩만 씁니다."
        )


def _mentioned_tracks(
    scene: Mapping[str, object], report: Report
) -> tuple[MentionedTrack, ...] | None:
    """mentioned_tracks. 필수인 목록이며, 항목마다 비어 있지 않은 title이 있다(ADR-042).

    항목의 스트리밍 서비스 곡 ID는 등록표의 read_refs로 읽는다(ADR-068, ADR-075). 등록표의 필드를
    적지 않았거나 null이면 그 서비스의 쌍이 없을 뿐 오류가 아니다. 형식에 맞지 않는 값은 필드마다
    오류 하나이며, 값을 고쳐 받지 않는다. 형식에 맞는 값은 등록표의 순서대로 그 곡의 쌍(refs)이
    된다. 같은 곡 ID가 여러 곡에 있어도 줄이지 않고 적힌 순서와 수 그대로 담는다. 한 항목의 오류는
    title, artist, 곡 ID를 따로 모두 낸다.
    """
    items = required_list(scene, "mentioned_tracks", "mentioned_tracks", report)
    if items is None:
        return None
    tracks: list[MentionedTrack] = []
    for position, item in enumerate(items):
        path = f"mentioned_tracks.{position}"
        track = as_object(item, path, report)
        if track is None:
            continue
        title = required_text(track, "title", f"{path}.title", report)
        if title == "":
            report(f"{path}.title이 빈 문자열입니다. 곡의 제목을 적어야 합니다.")
            title = None
        raw_artist = track.get("artist")
        artist: str | None = None
        artist_ok = raw_artist is None
        if raw_artist is not None and not isinstance(raw_artist, str):
            report(type_mismatch(f"{path}.artist", "문자열 또는 null", raw_artist))
        elif raw_artist is not None:
            artist = storable(raw_artist, f"{path}.artist", report)
            artist_ok = artist is not None
        read = read_refs(track)
        for field in read.invalid_fields:
            report(
                f"{path}.{field}({show(track.get(field))})가 스트리밍 서비스의 곡 ID 형식에 맞지 "
                "않습니다. 곡의 주소나 URI가 아니라 곡 ID만, 앞뒤에 공백 없이 문자열로 적습니다."
            )
        if title is not None and artist_ok and not read.invalid_fields:
            tracks.append(MentionedTrack(title=title, artist=artist, refs=read.refs))
    return tuple(tracks) if len(tracks) == len(items) else None
