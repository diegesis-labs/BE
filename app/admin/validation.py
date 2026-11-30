"""읽은 책 묶음을 검증하는 순수 로직(docs/AI_CONTRACT.md 5절, ADR-044, ADR-045, ADR-048).

BundleReader가 읽은 묶음(ReadBundle)을 받아 규격에 맞는지 검사하고, 맞으면 저장할 책(BookToStore)을
돌려준다. 어긋난 곳은 모두 모아 오류 목록으로 돌려준다. 검사의 순서는 E3 문서 S3.3의 그림과 같다.

1. 종류와 버전. 책 묶음이 아니거나 받는 규격 버전 번호가 아니면 manifest.json의 오류 하나로 끝낸다.
2. manifest.json. 필수 필드와 타입, book.id의 형식, 등록된 임베딩 모델과의 대조, files의 짝.
3. sentences.jsonl. 필수 필드와 타입, idx가 0부터 빠짐없이 이어지는가.
4. 챕터. chapter_no와 first_sentence_idx의 순서와 범위. 챕터의 오류는 manifest.json의 오류다.
5. scenes.jsonl. 필수 필드와 타입, id의 중복, 범위, 겹침, 평가 라벨, mentioned_tracks.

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
  문자열은 앞부분만 적는다.
- 규격에 없는 필드는 오류가 아니다.
"""

import json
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
)

MANIFEST_FILE = "manifest.json"
BOOK_BUNDLE_TYPE = "book"
# 책의 ID는 영소문자와 숫자의 낱말을 하이픈 하나로 잇고 64자 이하다(docs/AI_CONTRACT.md 4.1절).
# fullmatch로 쓴다. `$`는 끝의 줄바꿈 하나를 받아 주기 때문이다.
BOOK_ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BOOK_ID_MAX_LENGTH = 64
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
      None이다.
    - errors는 이 로직이 찾은 오류다. 읽기의 오류는 넣지 않는다. 합치는 것은 부르는 쪽의 일이다.
    """

    book: BookToStore | None
    errors: tuple[BundleError, ...]
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]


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
            book=None, errors=(stop,), ignored_fields=(), normalized_embeddings=()
        )
    checker = _BookChecker(bundle, registered_models)
    book = checker.check(cast("Mapping[str, object]", bundle.manifest))
    errors = tuple(checker.errors)
    return BookValidation(
        book=None if errors or bundle.errors else book,
        errors=errors,
        # 규격에 없는 필드는 아직 모으지 않는다.
        ignored_fields=(),
        # 벡터는 아직 검사하지도 정규화하지도 않는다.
        normalized_embeddings=(),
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
    - unregistered: named 가운데 등록되지 않은 이름.
    - complete: 목록을 읽었고, 비어 있지 않으며, 모든 항목의 이름을 읽었다. 거짓이면
      files.embeddings와의 짝을 보지 않는다. 짝이 안 맞는 것이 embedding_models의 그 문제 때문일 수
      있기 때문이다.
    """

    accepted: Mapping[str, int]
    named: Sequence[str]
    unregistered: Sequence[str]
    complete: bool


@dataclass(frozen=True)
class _Files:
    """manifest.json의 files를 읽은 것. 어느 파일인지 알 수 없으면 None이다.

    models는 accepted 모델의 이름에서 그 벡터 파일의 이름으로 간다.
    """

    sentences: str | None
    scenes: str | None
    models: Mapping[str, str]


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


class _BookChecker:
    """종류와 버전을 통과한 책 묶음 하나를 검사한다. 찾은 오류를 errors에 찾은 순서대로 모은다."""

    def __init__(self, bundle: ReadBundle, registered_models: Sequence[EmbeddingModelInfo]) -> None:
        self._bundle = bundle
        self._registered = {model.name: model.dim for model in registered_models}
        self.errors: list[BundleError] = []

    def _reporter(self, file: str, line_no: int | None = None) -> Report:
        def report(reason: str) -> None:
            self.errors.append(BundleError(file=file, reason=reason, line_no=line_no))

        return report

    def check(self, manifest: Mapping[str, object]) -> BookToStore | None:
        """묶음 전체를 검사하고, 모든 부분을 읽었으면 책을 돌려준다.

        오류가 있는지는 errors로 본다. 오류가 있어도 책을 돌려줄 수 있으므로 부르는 쪽이 가른다.
        """
        report = self._reporter(MANIFEST_FILE)
        _required(manifest, "created_at", "created_at", _STRING, report)
        book, raw_chapters = self._check_book(manifest, report)
        models = self._check_embedding_models(manifest, report)
        files = self._check_files(manifest, models, report)

        last_sentence_idx = (
            None if files.sentences is None else self._check_sentences(files.sentences)
        )
        chapters = (
            None
            if raw_chapters is None
            else self._check_chapters(raw_chapters, last_sentence_idx, report)
        )
        scenes = (
            None if files.scenes is None else self._check_scenes(files.scenes, last_sentence_idx)
        )

        if book is None or chapters is None or scenes is None:
            return None
        embeddings = self._embeddings_as_read(files.models)
        return BookToStore(
            id=book.id,
            title=book.title,
            author=book.author,
            language=book.language,
            chapters=tuple(chapters),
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
        title = _required_str(book, "title", "book.title", report)
        author = book.get("author")
        if author is not None and not isinstance(author, str):
            report(_type_mismatch("book.author", "문자열 또는 null", author))
            author = None
        language = _required_str(book, "language", "book.language", report)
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
            return _ModelList(accepted={}, named=[], unregistered=[], complete=False)
        if not items:
            report(
                "embedding_models가 빈 목록입니다. "
                "모든 장면에 벡터가 있어야 하므로 모델을 하나 이상 적어야 합니다."
            )
            return _ModelList(accepted={}, named=[], unregistered=[], complete=False)
        accepted: dict[str, int] = {}
        named: dict[str, None] = {}
        unregistered: list[str] = []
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
                unregistered.append(name)
            elif dim is not None and dim != registered_dim:
                report(
                    f"임베딩 모델({_show(name)})의 dim({dim})이 "
                    f"등록된 차원({registered_dim})과 다릅니다."
                )
            elif dim is not None:
                accepted[name] = dim
        return _ModelList(
            accepted=accepted, named=list(named), unregistered=unregistered, complete=complete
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
        model_files: dict[str, str] = {}
        if embeddings is not None and models.complete:
            for name in models.named:
                # 등록되지 않은 이름은 대개 이름을 잘못 적은 것이다. 그 이름의 파일이 없다는
                # 오류를 따로 내지 않는다.
                if name in models.unregistered:
                    continue
                file_name = embeddings.get(name, _MISSING)
                if file_name is _MISSING:
                    report(f"files.embeddings에 임베딩 모델({_show(name)})의 벡터 파일이 없습니다.")
                elif not isinstance(file_name, str):
                    report(_type_mismatch(f"files.embeddings의 {_show(name)}", "문자열", file_name))
                elif name in models.accepted:
                    model_files[name] = file_name
            for name in embeddings:
                if name not in models.named:
                    report(
                        f"files.embeddings에 embedding_models에 없는 임베딩 모델({_show(name)})이 "
                        "있습니다."
                    )
        return _Files(sentences=sentences, scenes=scenes, models=model_files)

    # --- 문장 ---------------------------------------------------------------------------

    def _check_sentences(self, name: str) -> int | None:
        """문장 파일을 검사하고 마지막 문장 인덱스를 돌려준다. 알 수 없으면 None이다.

        idx는 0부터 앞 문장에 1씩 더한 값이어야 한다. 따라 나오는 오류를 만들지 않도록:

        - idx를 읽을 수 없는 줄과 어댑터가 읽지 못한 줄은 기대한 인덱스를 가진 것으로 친다.
        - 이어지지 않는 줄을 만나면, 다음 줄은 그 줄을 기대한 인덱스로 쳐도(값을 잘못 적은 경우)
          그 줄의 값대로 쳐도(앞에서 줄이 빠지거나 겹친 경우) 이어지는 것으로 받는다.
        """
        lines = self._read_lines(name)
        if lines is None:
            return None
        unread = self._unread_line_nos(name)
        if not lines and not unread:
            self._reporter(name)(
                "문장이 하나도 없습니다. 책 묶음에는 문장이 하나 이상 있어야 합니다."
            )
            return None
        slots: list[tuple[int, JsonLine | None]] = [(line.line_no, line) for line in lines]
        slots.extend((line_no, None) for line_no in unread)
        slots.sort(key=lambda slot: slot[0])

        # 바로 앞 문장의 인덱스로 볼 수 있는 값. 앞의 것이 기대한 인덱스로 친 값이다.
        previous: tuple[int, ...] = (-1,)
        for line_no, line in slots:
            idx = None if line is None else self._check_sentence_line(name, line)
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
        return max(previous)

    def _check_sentence_line(self, name: str, line: JsonLine) -> int | None:
        """문장 한 줄의 필드를 검사하고 읽은 idx를 돌려준다. 읽을 수 없으면 None이다."""
        report = self._reporter(name, line.line_no)
        sentence = _as_object(line.value, "문장", report)
        if sentence is None:
            return None
        idx = _required_int(sentence, "idx", "idx", report)
        _required(sentence, "is_paragraph_start", "is_paragraph_start", _BOOLEAN, report)
        _required(sentence, "text", "text", _STRING, report)
        return idx

    # --- 챕터 ---------------------------------------------------------------------------

    def _check_chapters(
        self, items: list[object], last_sentence_idx: int | None, report: Report
    ) -> list[ChapterToStore] | None:
        """챕터를 검사한다. 마지막 문장 인덱스를 모르면 그것을 넘는지 보지 않는다.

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
            title = _required_str(chapter, "title", f"{path}.title", report)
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
        chapters: list[ChapterToStore] = []
        for position, (chapter_no, title, first) in enumerate(records):
            last = (
                records[position + 1][2] - 1 if position + 1 < len(records) else last_sentence_idx
            )
            chapters.append(
                ChapterToStore(
                    chapter_no=chapter_no,
                    title=title,
                    first_sentence_idx=first,
                    last_sentence_idx=last,
                    # 챕터의 본문은 아직 조립하지 않는다.
                    content={"paragraphs": []},
                )
            )
        return chapters

    # --- 장면 ---------------------------------------------------------------------------

    def _check_scenes(self, name: str, last_sentence_idx: int | None) -> list[_Scene] | None:
        """장면 파일을 검사한다. 모든 줄을 읽었고 모든 장면이 맞으면 장면의 목록을 돌려준다."""
        lines = self._read_lines(name)
        if lines is None:
            return None
        unread = self._unread_line_nos(name)
        if not lines and not unread:
            self._reporter(name)(
                "장면이 하나도 없습니다. 책 묶음에는 장면이 하나 이상 있어야 합니다."
            )
            return None
        scenes: list[_Scene] = []
        ranges: list[_Range] = []
        first_line_of: dict[str, int] = {}
        for line in sorted(lines, key=lambda line: line.line_no):
            scene = self._check_scene_line(name, line, last_sentence_idx, first_line_of, ranges)
            if scene is not None:
                scenes.append(scene)
        self._check_overlaps(name, ranges)
        if len(scenes) != len(lines) or unread:
            return None
        return scenes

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

        scene_id = _required_str(scene, "id", "id", report)
        if scene_id is not None:
            if scene_id in first_line_of:
                report(
                    f"id({_show(scene_id)})가 "
                    f"{first_line_of[scene_id]}번째 줄의 장면과 중복됩니다. "
                    "장면의 id는 묶음 안에서 겹치지 않아야 합니다."
                )
            else:
                first_line_of[scene_id] = line.line_no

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

        caption = _required_str(scene, "caption", "caption", report)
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
                    f"{partner}(문장 {covering.start}~{covering.end})과 겹칩니다."
                )
                continue
            covering = current

    # --- 읽은 파일 ----------------------------------------------------------------------

    def _read_lines(self, name: str) -> Sequence[JsonLine] | None:
        """manifest.json에 적힌 JSONL 파일의 줄. 어댑터가 읽지 못했으면 None이다.

        어댑터는 읽지 못한 파일의 오류를 errors에 담는다(app/core/ports.py). 그 약속과 달리 오류
        없이 파일이 빠져 있으면 그 파일의 오류를 낸다. 오류도 책도 없는 결과를 돌려주지 않기
        위해서다.
        """
        lines = self._bundle.jsonl_files.get(name)
        if lines is None and not any(error.file == name for error in self._bundle.errors):
            self._reporter(name)("묶음에서 이 파일을 읽지 못했습니다.")
        return lines

    def _unread_line_nos(self, name: str) -> list[int]:
        """어댑터가 읽지 못한 그 파일의 줄 번호. 겹치는 번호는 한 번이다."""
        line_nos: dict[int, None] = {}
        for error in self._bundle.errors:
            if error.file == name and error.line_no is not None:
                line_nos[error.line_no] = None
        return list(line_nos)

    def _embeddings_as_read(
        self, model_files: Mapping[str, str]
    ) -> dict[str, dict[str, list[float]]]:
        """모델마다, 장면 ID에서 벡터 파일의 그 행의 값으로 간다. 값은 검사하지 않고 받은 그대로다.

        같은 ID의 행이 여럿이면 앞의 것이다.
        """
        embeddings: dict[str, dict[str, list[float]]] = {}
        for model, file_name in model_files.items():
            vectors: dict[str, list[float]] = {}
            for row in self._bundle.vector_files.get(file_name, ()):
                if isinstance(row.id, str) and row.id not in vectors:
                    vectors[row.id] = cast("list[float]", list(row.embedding))
            embeddings[model] = vectors
        return embeddings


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
        report(f"필수 필드 {path}가 없습니다.")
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
        report(f"{key}({_show(value)})가 -1 이상 1 이하가 아닙니다.")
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
    return tuple(cast("list[str]", items))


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
        title = _required_str(track, "title", f"{path}.title", report)
        if title == "":
            report(f"{path}.title이 빈 문자열입니다. 곡의 제목을 적어야 합니다.")
            title = None
        artist = track.get("artist")
        if artist is not None and not isinstance(artist, str):
            report(_type_mismatch(f"{path}.artist", "문자열 또는 null", artist))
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
