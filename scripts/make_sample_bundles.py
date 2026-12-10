"""견본의 본문 파일로 예시 책 묶음(zip)을 만드는 스크립트(docs/DECISIONS.md의 D-58, E3의 S3.6).

텍스트팀의 실제 책 묶음이 오기 전에 프론트엔드와 이후 Epic이 쓸 책을 만든다. 견본의 본문 파일을
읽어 책마다 책 묶음(docs/AI_CONTRACT.md 4절, 규격 버전 1) zip 하나를 만든다. 견본의 본문에는 장면이
없으므로 장면을 기계적으로 나누고, 캡션과 평가 라벨과 직접 언급된 곡을 자리 채움으로 붙이고,
`test-random` 모델의 무작위 벡터를 붙인다. 이 묶음의 장면, 캡션, 벡터에는 뜻이 없다(D-58).

## 실행 방법

레포 최상위에서 `python -m`으로 실행한다.

    uv run python -m scripts.make_sample_bundles                  # samples/books.json → samples/
    uv run python -m scripts.make_sample_bundles --input PATH --output-dir DIR

기본값은 레포 최상위의 `samples/books.json`과 `samples/`이며, 출력은 `<출력 폴더>/<책 ID>.zip`이다.
`samples/`는 git이 무시한다. 본문 파일을 받는 방법과 만든 묶음을 올리는 방법은 README의 "예시 묶음
만들고 올리기" 절에 있다. 본문 파일을 받는 일과 묶음을 올리는 일은 사람이 한다.

## 입력

책의 목록(JSON 배열)이다. 프론트엔드 레포의 목이 쓰는 본문 파일과 같은 모양이다.

    [{"id": "unsu-joeun-nal", "title": "운수 좋은 날", "author": "현진건", "language": "ko",
      "chapters": [{"title": "1", "paragraphs": [["문장.", "문장."], ["문장."]]}]}]

`paragraphs`는 문단의 목록이고, 문단은 문장(문자열)의 목록이다. `author`는 없거나 null이어도 된다.
이 밖의 필드는 읽지 않으며 묶음에 옮기지 않는다.

## 만드는 묶음

- 본문은 입력 그대로다. 문장의 수, 순서, 글자를 바꾸지 않는다. `idx`는 책 전체에서 0부터 세고,
  `is_paragraph_start`는 입력의 문단이 시작하는 문장에서만 참이다. 챕터의 `chapter_no`는 1부터 세고,
  `first_sentence_idx`는 입력의 챕터 경계다.
- 장면은 챕터마다 첫 문단을 빼고, 나머지 문단을 앞에서부터 SCENE_PARAGRAPHS개씩 묶어 하나로 한다.
  그래서 장면은 문단의 첫 문장에서 시작해 문단의 마지막 문장에서 끝나고, 챕터를 넘지 않으며, 서로
  겹치지 않는다. 챕터의 첫 문단은 어느 장면에도 속하지 않는다. 이후 Epic이 "장면이 없는 위치"를
  이 책으로 확인하기 위해서다.
- 장면의 종류는 책 안의 순서대로 돌아가며 정한다. 직접 언급된 곡이 있는 장면, 평가 라벨이 있는
  장면, 둘 다 없는 장면이다. 그래서 장면이 세 개보다 적게 나오는 짧은 책은 묶는 문단의 수를 하나씩
  줄여 다시 나눈다. 문단 하나씩 묶어도 세 개보다 적으면 첫 챕터의 첫 문단만 비워 두고 나머지
  챕터의 첫 문단도 장면에 넣는다. 장면이 없는 위치는 책마다 하나 이상이면 되기 때문이다. 그래도 세
  개보다 적으면 만들지 않는다.
- 캡션, 평가 라벨, 직접 언급된 곡은 AI_CONTRACT.md의 규칙을 지키는 고정된 자리 채움이다. 캡션은
  영어 문장이며 본문을 담지 않는다.
- 직접 언급된 곡은 세 곡이다. 그 가운데 `Gymnopédies: No. 1`과 `Clair de lune`의 항목에는 사람이
  Spotify에서 곡을 확인하고 고른 Spotify 트랙 ID(`spotify_track_id`)가 있다(D-68). 이 값을
  지어내거나 고치지 않는다. `Arirang`에는 ID가 없으며, 그 항목에는 `spotify_track_id`의 키를 적지
  않는다. ID가 없는 언급된 곡은 지정 곡 후보가 되지 않는다는 것을 이 묶음으로 보기 위해서다.
- 벡터는 `test-random` 모델의 512차원이다. 실제 모델의 이름(`muq-mulan`)을 쓰지 않는다. 가짜
  벡터가 실제 음악 벡터와 비교되면 안 되기 때문이다(D-58). 값은 길이가 1이 되도록 정규화한 뒤 32비트
  실수로 담는다. 32비트로 바꾼 뒤에도 길이는 1에서 0.001 안에 있으므로, 백엔드는 "정규화했다"고
  알리지 않는다(ADR-045).
- 규격에 없는 필드를 넣지 않는다. 그래서 백엔드의 검증을 오류 없이, 무시한 필드 없이, 정규화한
  벡터 없이 통과한다.

## 같은 입력에는 같은 바이트

다시 만들 때마다 내용이 달라지면 무엇을 올렸는지 알 수 없다. 그래서 실행마다 달라지는 것을 쓰지
않는다. 예시 음악 묶음을 만드는 스크립트(make_sample_music_bundle.py)도 같은 규칙으로 만들므로,
벡터, manifest.json, JSONL, Parquet, zip을 만드는 함수(placeholder_vectors, manifest_bytes,
jsonl_bytes, parquet_bytes, zip_bytes)와 고정된 시각을 이 파일에서 가져다 쓴다. 이 함수들을
고치면 두 묶음이 함께 바뀐다.

- 무작위 벡터의 시드는 책의 ID다. 값은 책의 ID를 시드로 한 SHAKE-256(hashlib)의 출력에서 만든다.
  `random` 모듈은 쓰지 않는다. ruff의 S311이 그 모듈을 쓴 코드를 막기 때문이다(ADR-027). 실행마다
  달라지는 `hash()`도 쓰지 않는다.
- `manifest.json`의 `created_at`과 zip 안의 파일 시각은 고정된 값이다. zip 안의 파일의 순서, 압축
  방식과 수준, 파일의 속성도 고정한다. JSON은 키를 정해진 순서로, 정해진 구분자로 쓴다.
- Parquet에는 만든 시각 같은 실행마다 달라지는 값이 들어가지 않는다. 압축은 하지 않는다. zip이
  압축한다.

## 지키는 것

- 네트워크를 쓰지 않고, 데이터베이스와 서버에 접속하지 않으며, 설정 클래스(`app/core/config.py`)를
  읽지 않는다. `DATABASE_URL`이 없어도 돈다.
- `app/`의 코드를 import하지 않는다. 스크립트가 검증 로직을 가져다 쓰면 검증이 틀렸을 때 스크립트도
  같이 틀린다. 스크립트는 규격만 보고 만들고, 테스트가 백엔드의 검증에 넣어 본다
  (tests/infra/test_make_sample_bundles.py).
- Parquet를 만들기 위해 pyarrow를 쓴다. pandas와 numpy는 쓰지 않는다(ADR-046).
- 입력이 없거나 틀리면 어떤 파일도 만들지 않는다. 모든 책을 메모리에서 다 만든 뒤에야 쓴다. 일부
  책의 zip만 남으면 무엇이 최신인지 알 수 없기 때문이다.

## 종료 코드

- 0: 책마다 zip을 만들었다.
- 2: 입력 파일이 없거나, JSON으로 읽을 수 없거나, 모양이 틀렸거나, 백엔드가 저장할 수 없는
  글자(U+0000, 짝이 없는 서로게이트)가 있다. 어떤 파일도 만들지 않았다.
"""

import argparse
import hashlib
import io
import json
import math
import re
import struct
import sys
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = REPO_ROOT / "samples" / "books.json"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "samples"
# 본문 파일을 받는 방법이 적힌 README의 절. 입력 파일이 없을 때 알린다.
README_SECTION = "예시 묶음 만들고 올리기"

# 책 묶음의 규격(docs/AI_CONTRACT.md 4절). 이 스크립트는 규격 1의 묶음을 만드는 코드다.
SCHEMA_VERSION_NO = 1
MANIFEST_FILE = "manifest.json"
SENTENCES_FILE = "sentences.jsonl"
SCENES_FILE = "scenes.jsonl"
# 예시 묶음의 무작위 벡터에 붙이는 모델(ADR-043, D-58). 실제 모델의 이름을 쓰지 않는다.
MODEL_NAME = "test-random"
MODEL_DIM = 512
EMBEDDINGS_FILE = f"scene_embeddings.{MODEL_NAME}.parquet"
# 책의 ID는 영소문자와 숫자의 낱말을 하이픈 하나로 잇고 64자 이하다(docs/AI_CONTRACT.md 4.1절).
# 출력 파일의 이름에도 들어가므로, 이 형식이 아니면 만들지 않는다.
BOOK_ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BOOK_ID_MAX_LENGTH = 64
# 백엔드가 저장하지 못해 거부하는 글자. U+0000은 데이터베이스의 text에 담기지 않고, 짝이 없는
# 서로게이트는 UTF-8로 나타낼 수 없다. 입력의 JSON에 \u0000이나 \ud800 같은 이스케이프로 들어올 수
# 있다. 이 글자가 든 책은 백엔드의 검증을 통과하지 못하므로 만들지 않는다.
UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# 고정된 시각. 같은 입력에서 바이트까지 같은 zip이 나와야 하므로 지금 시각을 쓰지 않는다.
CREATED_AT = "2026-12-01T00:00:00Z"
ZIP_DATE_TIME = (2026, 12, 1, 0, 0, 0)
ZIP_COMPRESS_LEVEL = 9
ZIP_FILE_MODE = 0o100644  # 일반 파일, rw-r--r--
ZIP_CREATE_SYSTEM_UNIX = 3

# 장면 하나로 묶는 문단의 수. 챕터의 첫 문단은 장면에 넣지 않는다. 짧은 책은 이보다 적게 묶고,
# 그래도 모자라면 첫 챕터의 첫 문단만 비워 둔다(plan_scenes).
SCENE_PARAGRAPHS = 3

# 장면의 종류. 책 안의 장면 순서대로 돌아가며 붙인다.
KIND_MENTIONED = 0  # 직접 언급된 곡이 있는 장면
KIND_LABELED = 1  # 평가 라벨이 있는 장면
KIND_PLAIN = 2  # 둘 다 없는 장면
KIND_COUNT = 3

# 자리 채움의 값. 캡션은 영어이며 본문을 담지 않는다. 평가 라벨과 직접 언급된 곡은
# docs/AI_CONTRACT.md 2절과 4.3절의 규칙을 지킨다.
CAPTIONS = (
    "placeholder caption: slow, quiet solo piano",
    "placeholder caption: warm acoustic guitar, gentle and steady",
    "placeholder caption: tense low strings with a slow build",
    "placeholder caption: bright folk melody with light percussion",
    "placeholder caption: soft ambient pads, calm and distant",
)


@dataclass(frozen=True)
class Labels:
    valence: float
    arousal: float
    tags: tuple[str, ...]
    gems: tuple[str, ...]


LABELS = (
    Labels(valence=-0.6, arousal=-0.35, tags=("sad", "quiet"), gems=("sadness", "nostalgia")),
    Labels(
        valence=0.5,
        arousal=0.4,
        tags=("warm", "hopeful"),
        gems=("tenderness", "joyful_activation"),
    ),
    Labels(valence=-0.2, arousal=0.7, tags=("tense", "dark"), gems=("tension",)),
)


@dataclass(frozen=True)
class Track:
    """언급된 곡 하나. spotify_track_id는 사람이 Spotify에서 곡을 확인하고 고른 값이다(D-68).

    값이 없는 곡의 항목에는 spotify_track_id의 키를 적지 않는다(docs/AI_CONTRACT.md 4.3절).
    """

    title: str
    artist: str | None
    spotify_track_id: str | None = None


# 언급된 곡의 Spotify 트랙 ID를 적는 필드(docs/AI_CONTRACT.md 4.3절).
SPOTIFY_TRACK_ID_FIELD = "spotify_track_id"

MENTIONED_TRACKS = (
    (
        Track(
            title="Gymnopédies: No. 1",
            artist="Erik Satie",
            spotify_track_id="0hZBK2IS2uKdWVwEWXX1vB",
        ),
    ),
    (
        Track(
            title="Clair de lune",
            artist="Claude Debussy",
            spotify_track_id="6Er8Fz6fuZNi5cvwQjv1ya",
        ),
        Track(title="Arirang", artist=None),
    ),
)


# --- 입력 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceChapter:
    title: str
    paragraphs: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class SourceBook:
    id: str
    title: str
    author: str | None
    language: str
    chapters: tuple[SourceChapter, ...]


def parse_books(value: object) -> tuple[list[SourceBook], list[str]]:
    """입력의 JSON을 책의 목록으로 읽는다. 틀린 곳은 모두 모아 (위치: 이유)의 문장으로 돌려준다."""
    if not isinstance(value, list):
        return [], ["최상위가 책의 목록(JSON 배열)이 아니다."]
    items: list[object] = list(value)
    if not items:
        return [], ["책이 하나도 없다."]
    books: list[SourceBook] = []
    problems: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        where = f"books[{index}]"
        book = _parse_book(item, where, problems)
        if book is None:
            continue
        if book.id in seen:
            problems.append(f"{where}.id: {book.id!r}이(가) 앞의 책과 겹친다.")
            continue
        seen.add(book.id)
        books.append(book)
    return books, problems


def _parse_book(item: object, where: str, problems: list[str]) -> SourceBook | None:
    if not isinstance(item, dict):
        problems.append(f"{where}: 객체가 아니다.")
        return None
    book: dict[str, object] = dict(item)
    before = len(problems)

    book_id = _required_str(book, "id", where, problems)
    if book_id is not None and not (
        BOOK_ID_PATTERN.fullmatch(book_id) and len(book_id) <= BOOK_ID_MAX_LENGTH
    ):
        problems.append(
            f"{where}.id: {book_id[:BOOK_ID_MAX_LENGTH]!r}은(는) 책의 ID가 될 수 없다. 영소문자와 "
            f"숫자의 낱말을 하이픈 하나로 잇고 {BOOK_ID_MAX_LENGTH}자 이하여야 한다"
            "(AI_CONTRACT.md 4.1절)."
        )
    title = _required_str(book, "title", where, problems)
    language = _required_str(book, "language", where, problems)
    author = book.get("author")
    if author is not None and not isinstance(author, str):
        problems.append(f"{where}.author: 문자열이나 null이어야 한다.")
    for key, text in (("title", title), ("language", language), ("author", author)):
        if isinstance(text, str):
            _check_storable(text, f"{where}.{key}", problems)

    chapters: list[SourceChapter] = []
    raw_chapters = book.get("chapters")
    if not isinstance(raw_chapters, list) or not raw_chapters:
        problems.append(f"{where}.chapters: 챕터가 하나 이상 있는 목록이어야 한다.")
    else:
        for chapter_index, raw_chapter in enumerate(list(raw_chapters)):
            chapter = _parse_chapter(raw_chapter, f"{where}.chapters[{chapter_index}]", problems)
            if chapter is not None:
                chapters.append(chapter)

    if len(problems) > before:
        return None
    assert book_id is not None and title is not None and language is not None
    return SourceBook(
        id=book_id,
        title=title,
        author=author if isinstance(author, str) else None,
        language=language,
        chapters=tuple(chapters),
    )


def _parse_chapter(item: object, where: str, problems: list[str]) -> SourceChapter | None:
    if not isinstance(item, dict):
        problems.append(f"{where}: 객체가 아니다.")
        return None
    chapter: dict[str, object] = dict(item)
    before = len(problems)
    title = _required_str(chapter, "title", where, problems)
    if title is not None:
        _check_storable(title, f"{where}.title", problems)
    paragraphs: list[tuple[str, ...]] = []
    raw_paragraphs = chapter.get("paragraphs")
    if not isinstance(raw_paragraphs, list) or not raw_paragraphs:
        problems.append(f"{where}.paragraphs: 문단이 하나 이상 있는 목록이어야 한다.")
    else:
        for paragraph_index, raw_paragraph in enumerate(list(raw_paragraphs)):
            paragraph_where = f"{where}.paragraphs[{paragraph_index}]"
            if not isinstance(raw_paragraph, list) or not raw_paragraph:
                problems.append(f"{paragraph_where}: 문장이 하나 이상 있는 목록이어야 한다.")
                continue
            sentences: list[str] = []
            for sentence_index, sentence in enumerate(list(raw_paragraph)):
                if isinstance(sentence, str):
                    _check_storable(sentence, f"{paragraph_where}[{sentence_index}]", problems)
                    sentences.append(sentence)
                else:
                    problems.append(f"{paragraph_where}[{sentence_index}]: 문자열이 아니다.")
            paragraphs.append(tuple(sentences))
    if len(problems) > before:
        return None
    assert title is not None
    return SourceChapter(title=title, paragraphs=tuple(paragraphs))


def _required_str(item: dict[str, object], key: str, where: str, problems: list[str]) -> str | None:
    value = item.get(key)
    if not isinstance(value, str):
        problems.append(f"{where}.{key}: 문자열이어야 한다.")
        return None
    return value


def _check_storable(text: str, where: str, problems: list[str]) -> None:
    """백엔드가 저장할 수 없는 글자가 있으면 그 위치와 코드 포인트를 problems에 담는다.

    글자 자체는 적지 않는다. 짝이 없는 서로게이트는 출력할 수 없고, U+0000은 보이지 않는다.
    """
    found = UNSTORABLE_CHARACTER.search(text)
    if found is not None:
        problems.append(
            f"{where}: {found.start() + 1}번째 글자(U+{ord(found.group()):04X})는 백엔드가 "
            "저장할 수 없다."
        )


# --- 장면 나누기 --------------------------------------------------------------------------


@dataclass(frozen=True)
class SceneRange:
    start: int
    end: int


def plan_scenes(book: SourceBook) -> list[SceneRange]:
    """챕터마다 첫 문단을 빼고 나머지 문단을 SCENE_PARAGRAPHS개씩 묶어 장면으로 한다.

    그러면 장면이 KIND_COUNT개에 못 미치는 짧은 책은, 묶는 문단의 수를 하나씩 줄여 다시 나눈다.
    장면의 세 종류를 모두 담기 위해서다. 문단 하나씩 묶어도 모자라면 첫 챕터의 첫 문단만 비워 두고
    나머지 챕터의 첫 문단도 장면에 넣는다. 짧은 챕터가 여러 개인 책은 챕터마다 첫 문단을 비우면
    장면이 남지 않기 때문이다. 장면이 없는 위치는 책마다 하나 이상이면 된다(E3 S3.6). 그래도
    모자라면 그 장면들을 돌려주며, 거부하는 것은 부르는 쪽이다.
    """
    for paragraphs_per_scene in range(SCENE_PARAGRAPHS, 0, -1):
        scenes = _group_paragraphs(book, paragraphs_per_scene, every_chapter_opening_left=True)
        if len(scenes) >= KIND_COUNT:
            return scenes
    return _group_paragraphs(book, 1, every_chapter_opening_left=False)


def _group_paragraphs(
    book: SourceBook, paragraphs_per_scene: int, *, every_chapter_opening_left: bool
) -> list[SceneRange]:
    """첫 문단을 빼고 나머지 문단을 paragraphs_per_scene개씩 묶어 장면으로 한다.

    every_chapter_opening_left이면 챕터마다 첫 문단을 빼고, 아니면 첫 챕터의 첫 문단만 뺀다.
    """
    scenes: list[SceneRange] = []
    idx = 0
    for chapter_no, chapter in enumerate(book.chapters):
        ranges: list[tuple[int, int]] = []
        for paragraph in chapter.paragraphs:
            ranges.append((idx, idx + len(paragraph) - 1))
            idx += len(paragraph)
        # 빼는 첫 문단은 장면이 없는 위치로 남긴다. 첫 챕터의 첫 문단은 언제나 남긴다.
        rest = ranges[1:] if every_chapter_opening_left or chapter_no == 0 else ranges
        for offset in range(0, len(rest), paragraphs_per_scene):
            group = rest[offset : offset + paragraphs_per_scene]
            scenes.append(SceneRange(start=group[0][0], end=group[-1][1]))
    return scenes


# --- 묶음 만들기 --------------------------------------------------------------------------


@dataclass(frozen=True)
class SampleBundle:
    book_id: str
    data: bytes
    sentence_count: int
    scene_count: int


def build_bundle(book: SourceBook, scenes: Sequence[SceneRange]) -> SampleBundle:
    """책 한 권의 묶음 zip을 메모리에서 만든다."""
    sentences: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []
    for chapter_no, chapter in enumerate(book.chapters, start=1):
        chapters.append(
            {"chapter_no": chapter_no, "title": chapter.title, "first_sentence_idx": len(sentences)}
        )
        for paragraph in chapter.paragraphs:
            for position, text in enumerate(paragraph):
                sentences.append(
                    {"idx": len(sentences), "is_paragraph_start": position == 0, "text": text}
                )

    manifest = {
        "bundle_type": "book",
        "schema_version_no": SCHEMA_VERSION_NO,
        "created_at": CREATED_AT,
        "book": {
            "id": book.id,
            "title": book.title,
            "author": book.author,
            "language": book.language,
            "chapters": chapters,
        },
        "embedding_models": [{"name": MODEL_NAME, "dim": MODEL_DIM}],
        "files": {
            "sentences": SENTENCES_FILE,
            "scenes": SCENES_FILE,
            "embeddings": {MODEL_NAME: EMBEDDINGS_FILE},
        },
    }
    scene_lines = [_scene_line(number, scene) for number, scene in enumerate(scenes)]
    scene_ids = [line["id"] for line in scene_lines]
    vectors = placeholder_vectors(book.id, len(scene_ids))

    entries = (
        (MANIFEST_FILE, manifest_bytes(manifest)),
        (SENTENCES_FILE, jsonl_bytes(sentences)),
        (SCENES_FILE, jsonl_bytes(scene_lines)),
        (EMBEDDINGS_FILE, parquet_bytes(scene_ids, vectors)),
    )
    return SampleBundle(
        book_id=book.id,
        data=zip_bytes(entries),
        sentence_count=len(sentences),
        scene_count=len(scene_lines),
    )


def _scene_line(number: int, scene: SceneRange) -> dict[str, Any]:
    """장면 하나. 키의 순서는 docs/AI_CONTRACT.md 4.3절의 표와 같다."""
    line: dict[str, Any] = {
        "id": f"scene_{number + 1:04d}",
        "start_sentence_idx": scene.start,
        "end_sentence_idx": scene.end,
        "caption": CAPTIONS[number % len(CAPTIONS)],
    }
    kind = number % KIND_COUNT
    turn = number // KIND_COUNT
    if kind == KIND_LABELED:
        labels = LABELS[turn % len(LABELS)]
        line["valence"] = labels.valence
        line["arousal"] = labels.arousal
        line["tags"] = list(labels.tags)
        line["gems"] = list(labels.gems)
    tracks = MENTIONED_TRACKS[turn % len(MENTIONED_TRACKS)] if kind == KIND_MENTIONED else ()
    line["mentioned_tracks"] = [_track_item(track) for track in tracks]
    return line


def _track_item(track: Track) -> dict[str, Any]:
    """언급된 곡의 항목 하나. 키의 순서는 docs/AI_CONTRACT.md 4.3절의 표와 같다.

    Spotify 트랙 ID가 없는 곡에는 그 키를 적지 않는다.
    """
    item: dict[str, Any] = {"title": track.title, "artist": track.artist}
    if track.spotify_track_id is not None:
        item[SPOTIFY_TRACK_ID_FIELD] = track.spotify_track_id
    return item


def placeholder_vectors(seed: str, count: int) -> list[list[float]]:
    """seed(책이나 곡의 ID)를 시드로 한 무작위 벡터 count개. 길이 1로 정규화한 32비트 실수다.

    SHAKE-256의 출력을 4바이트씩 부호 없는 정수로 읽어 -1 이상 1 미만의 값으로 바꾼다. 같은 ID에는
    언제나 같은 값이, 다른 ID에는 다른 값이 나온다. 한 ID의 벡터 count개는 출력의 서로 다른 자리에서
    읽으므로 서로 다르다.
    """
    values_count = MODEL_DIM * count
    stream = hashlib.shake_256(seed.encode("utf-8")).digest(4 * values_count)
    words = struct.unpack(f"<{values_count}I", stream)
    vectors: list[list[float]] = []
    for start in range(0, values_count, MODEL_DIM):
        values = [word / 2**31 - 1.0 for word in words[start : start + MODEL_DIM]]
        norm = math.hypot(*values)
        vectors.append(_as_float32([value / norm for value in values]))
    return vectors


def _as_float32(values: Sequence[float]) -> list[float]:
    """32비트 실수로 반올림한 값. Parquet에 담기는 값과 같다."""
    packed = struct.pack(f"<{len(values)}f", *values)
    return list(struct.unpack(f"<{len(values)}f", packed))


_JSON_OPTIONS: dict[str, Any] = {"ensure_ascii": False, "allow_nan": False}


def manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """manifest.json의 내용. 들여쓰기 2칸이고 끝에 줄바꿈이 하나 있다."""
    return (json.dumps(manifest, **_JSON_OPTIONS, indent=2) + "\n").encode("utf-8")


def jsonl_bytes(lines: Sequence[dict[str, Any]]) -> bytes:
    text = "".join(
        json.dumps(line, **_JSON_OPTIONS, separators=(",", ":")) + "\n" for line in lines
    )
    return text.encode("utf-8")


def parquet_bytes(ids: Sequence[str], vectors: Sequence[Sequence[float]]) -> bytes:
    table = pa.table(
        {
            "id": pa.array(ids, pa.string()),
            "embedding": pa.array(vectors, pa.list_(pa.float32())),
        }
    )
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="none")
    return sink.getvalue().to_pybytes()


def zip_bytes(entries: Sequence[tuple[str, bytes]]) -> bytes:
    """항목을 적힌 순서대로, 고정된 시각과 속성과 압축으로 zip의 최상위에 담는다."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries:
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = ZIP_CREATE_SYSTEM_UNIX
            info.external_attr = ZIP_FILE_MODE << 16
            archive.writestr(info, content, compresslevel=ZIP_COMPRESS_LEVEL)
    return buffer.getvalue()


# --- 진입점 -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Args:
    input: Path
    output_dir: Path


def parse_args(argv: Sequence[str] | None) -> Args:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.make_sample_bundles",
        description=(
            "견본의 본문 파일을 읽어 책마다 test-random 모델의 무작위 벡터를 담은 예시 책 묶음 "
            "zip을 만든다(D-58)."
        ),
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="견본의 본문 파일. 기본값은 레포 최상위의 samples/books.json이다.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="<책 ID>.zip을 만들 폴더. 기본값은 레포 최상위의 samples/다.",
    )
    namespace = parser.parse_args(argv)
    return Args(input=namespace.input, output_dir=namespace.output_dir)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    if not args.input.is_file():
        print(
            f'입력 파일 {args.input}이(가) 없다. README의 "{README_SECTION}" 절을 보고 견본의 '
            "본문 파일을 받아 둔 뒤 다시 돌려라. 어떤 파일도 만들지 않았다.",
            file=sys.stderr,
        )
        return 2
    try:
        value: object = json.loads(args.input.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, ValueError, RecursionError:
        print(
            f"입력 파일 {args.input}을(를) UTF-8의 JSON으로 읽지 못했다. "
            "어떤 파일도 만들지 않았다.",
            file=sys.stderr,
        )
        return 2

    books, problems = parse_books(value)
    plans: list[tuple[SourceBook, list[SceneRange]]] = []
    for book in books:
        scenes = plan_scenes(book)
        if len(scenes) < KIND_COUNT:
            problems.append(
                f"{book.id}: 장면을 {KIND_COUNT}개 이상 나눌 만큼 문단이 없다. 첫 챕터의 첫 "
                f"문단만 빼고 문단 하나씩을 장면 하나로 묶어도 장면이 {len(scenes)}개뿐이다."
            )
        plans.append((book, scenes))
    if problems:
        print(
            f"입력 파일 {args.input}에 틀린 것이 있어 어떤 파일도 만들지 않았다.", file=sys.stderr
        )
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 2

    # 모든 책을 메모리에서 다 만든 뒤에 쓴다.
    bundles = [build_bundle(book, scenes) for book, scenes in plans]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for bundle in bundles:
        path = args.output_dir / f"{bundle.book_id}.zip"
        path.write_bytes(bundle.data)
        print(
            f"{path}: 문장 {bundle.sentence_count}개, 장면 {bundle.scene_count}개, "
            f"{len(bundle.data):,}바이트"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
