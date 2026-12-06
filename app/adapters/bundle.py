"""BundleReader 포트의 zip 구현(ADR-045, ADR-046, ADR-048).

올린 묶음 파일(zip)의 바이트를 메모리에서 열고, manifest.json과 거기에 적힌 JSONL 파일과 벡터
파일(Parquet)을 읽는다. 책 묶음과 음악 묶음을 같은 규칙으로 읽으며, 묶음의 종류(bundle_type)는 보지
않는다. 하는 판단은 "읽을 수 있는가"뿐이다. 규격(필수 필드, 값의 타입과 범위, 참조, 벡터의 차원과
값)은 보지 않으며, 그것은 app/admin/의 검증 로직이 한다(ADR-048).

- 예외를 던지지 않는다. zipfile, json, pyarrow, 디코딩이 내는 예외를 모두 받아, 읽지 못한 것을
  BundleError로 돌려준다(app/core/ports.py).
- 디스크에 풀지 않는다. extract와 extractall을 부르지 않고 임시 파일을 만들지 않는다. zip 안의 파일
  이름은 zip 안에서 항목을 찾는 열쇠로만 쓰고 파일시스템의 경로로 쓰지 않는다. `../`가 든 이름으로
  서버의 파일을 덮어쓰는 공격을 원천적으로 없애기 위해서다(E3 "못 박을 것").
- 푼 크기는 zip의 목차(central directory)에 적힌 값의 합으로 먼저 확인하고, 그 전에는 어떤 항목도
  열지 않는다. 항목을 읽을 때에도 목차에 적힌 크기보다 많이 풀지 않는다. 작게 압축된 큰 파일로
  메모리를 바닥내는 공격을 막기 위해서다(ADR-045).
- 그래서 압축하지 않았거나(STORED) deflate로 압축한(DEFLATED) 항목만 연다. zipfile은 이 두
  방식에서만 풀 양을 정해 두고 풀며, bzip2, LZMA, Zstandard 같은 다른 방식은 읽은 압축 덩어리를
  끝까지 푼 뒤에 자른다. 그런 항목은 열지 않고 그 파일의 오류로 둔다.
- reason에는 무엇을 읽지 못했는지만 적는다. 묶음의 본문(문장, 캡션)은 넣지 않는다.
- app/ 안에서 pyarrow를 import하는 파일은 이것뿐이다(ADR-046). pandas와 numpy는 쓰지 않는다.
"""

import io
import json
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import NoReturn, Self

import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import Settings
from app.core.ports import BundleError, JsonLine, ReadBundle, VectorRow

MANIFEST_FILE = "manifest.json"
# 설정값의 1MB는 1024×1024바이트다(docs/CONFIGURATION.md 3.6절, ADR-045).
BYTES_PER_MB = 1024 * 1024
# manifest.json의 files에서 JSONL 파일의 이름이 적힌 키. 책 묶음의 키(docs/AI_CONTRACT.md 4.1절)와
# 음악 묶음의 키(3.1절)다. 묶음의 종류(bundle_type)는 보지 않고, files에 적힌 키의 파일을 읽는다.
JSONL_FILE_KEYS = ("sentences", "scenes", "tracks", "segments")
# 벡터 파일에서 값을 읽는 열. 다른 열의 값은 읽지 않는다(docs/AI_CONTRACT.md 3.4절, 4.4절). 다만
# pyarrow는 파일을 열 때 꼬리의 메타데이터에서 모든 열과 행 그룹의 정보를 해석한다(3차 리뷰 SEC-1).
ID_COLUMN = "id"
EMBEDDING_COLUMN = "embedding"
# 목차에 적힌 크기보다 많이 풀지 않고 읽을 수 있는 압축 방식(위의 모듈 설명).
BOUNDED_COMPRESS_TYPES = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})


class _UnreadableFile(Exception):
    """파일 하나를 읽지 못했다. reason은 그 파일의 BundleError에 담긴다."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ZipBundleReader:
    """zip 묶음을 메모리에서 읽는다. BundleReader(app/core/ports.py)를 구조적으로 만족한다.

    상태를 갖지 않으므로 여러 스레드에서 함께 불러도 된다.
    """

    def __init__(self, *, max_uncompressed_bytes: int) -> None:
        """max_uncompressed_bytes는 묶음을 푼 크기의 합의 상한이다. 합이 이와 같으면 받는다."""
        self._max_uncompressed_bytes = max_uncompressed_bytes

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """상한은 BUNDLE_MAX_UNCOMPRESSED_SIZE_MB를 1024×1024바이트의 MB로 바꾼 값이다."""
        return cls(max_uncompressed_bytes=settings.bundle_max_uncompressed_size_mb * BYTES_PER_MB)

    def read(self, data: bytes) -> ReadBundle:
        """묶음 파일의 바이트를 zip 열기, 푼 크기 확인, manifest.json, 적힌 파일의 순서로 읽는다."""
        try:
            # 목차만 읽고 항목은 풀지 않는다. 빈 바이트, zip이 아닌 바이트, 잘린 zip이 걸린다.
            archive = zipfile.ZipFile(io.BytesIO(data))
        except Exception:  # zipfile은 BadZipFile 말고도 OSError, EOFError 등을 낸다.
            return _unread_bundle(BundleError(file="", reason="zip 파일로 읽을 수 없습니다."))
        with archive:
            return self._read_archive(archive)

    def _read_archive(self, archive: zipfile.ZipFile) -> ReadBundle:
        infos = archive.infolist()
        # 폴더 항목과 manifest.json에 적히지 않은 항목까지 모두 더한다. 압축된 크기가 아니라 푼
        # 크기(file_size)다.
        total = sum(info.file_size for info in infos)
        if total > self._max_uncompressed_bytes:
            return _unread_bundle(
                BundleError(
                    file="",
                    reason=(
                        f"묶음을 푼 크기의 합({total:,}바이트)이 "
                        f"상한({self._max_uncompressed_bytes:,}바이트)을 넘습니다."
                    ),
                )
            )
        # 이름은 zip 안에서 항목을 찾는 열쇠로만 쓴다. 같은 이름이 둘이면 zipfile처럼 뒤의 것이다.
        by_name = {info.filename: info for info in infos if not info.is_dir()}
        entries = _Entries(
            by_name=by_name,
            names_in_folders=frozenset(
                entry.rsplit("/", 1)[-1] for entry in by_name if "/" in entry
            ),
        )

        try:
            manifest = _parse_json_file(_extract(archive, entries, MANIFEST_FILE))
        except _UnreadableFile as error:
            return _unread_bundle(BundleError(file=MANIFEST_FILE, reason=error.reason))

        jsonl_names, vector_names = _named_files(manifest)
        errors: list[BundleError] = []
        jsonl_files: dict[str, list[JsonLine]] = {}
        vector_files: dict[str, list[VectorRow]] = {}
        for name in jsonl_names:
            try:
                text = _decode_utf8(_extract(archive, entries, name))
            except _UnreadableFile as error:
                errors.append(BundleError(file=name, reason=error.reason))
                continue
            lines, line_errors = _parse_jsonl(name, text)
            jsonl_files[name] = lines
            errors.extend(line_errors)
        for name in vector_names:
            try:
                vector_files[name] = _parse_vectors(_extract(archive, entries, name))
            except _UnreadableFile as error:
                errors.append(BundleError(file=name, reason=error.reason))
        return ReadBundle(
            manifest_read=True,
            manifest=manifest,
            jsonl_files=jsonl_files,
            vector_files=vector_files,
            # 한 이름이 JSONL과 벡터 파일에 함께 적힌 채 없으면 같은 오류가 둘이다. 하나만 담는다.
            errors=list(dict.fromkeys(errors)),
        )


def _unread_bundle(error: BundleError) -> ReadBundle:
    """manifest.json까지 가지 못했거나 manifest.json을 읽지 못한 묶음."""
    return ReadBundle(
        manifest_read=False, manifest=None, jsonl_files={}, vector_files={}, errors=[error]
    )


def _named_files(manifest: object) -> tuple[list[str], list[str]]:
    """manifest.json의 files에서 JSONL 파일과 벡터 파일의 이름을 꺼낸다.

    모양이 기대와 다르면(manifest나 files가 객체가 아님, 이름이 문자열이 아님) 꺼낼 수 있는 것만
    꺼낸다. 그것을 오류로 올리는 것은 검증 로직이다(ADR-048).
    """
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, dict):
        return [], []
    jsonl_names = _unique_names(files.get(key) for key in JSONL_FILE_KEYS)
    embeddings = files.get("embeddings")
    vector_names = _unique_names(embeddings.values()) if isinstance(embeddings, dict) else []
    return jsonl_names, vector_names


def _unique_names(values: Iterable[object]) -> list[str]:
    """문자열인 값만 처음 나온 순서대로, 겹치지 않게 모은다. 같은 파일을 두 번 읽지 않는다.

    이름의 수에 비례하는 시간에 끝낸다. 목록에서 겹침을 찾으면 이름의 수의 제곱만큼 견주게 된다.
    """
    return list(dict.fromkeys(value for value in values if isinstance(value, str)))


@dataclass(frozen=True)
class _Entries:
    """zip의 항목을 이름으로 찾는 표.

    by_name은 폴더 항목을 뺀 이름에서 항목으로 간다. names_in_folders는 폴더 안에 든 항목의 파일
    이름이다. 한 번만 모아 두어, 없는 파일마다 모든 항목을 훑지 않는다.
    """

    by_name: Mapping[str, zipfile.ZipInfo]
    names_in_folders: frozenset[str]


def _extract(archive: zipfile.ZipFile, entries: _Entries, name: str) -> bytes:
    """zip의 최상위에서 name 항목을 메모리로 꺼낸다. 목차에 적힌 크기보다 많이 풀지 않는다.

    `/`가 든 이름은 zip에 그 항목이 있어도 꺼내지 않는다. 파일은 zip의 최상위에 두고
    manifest.json에는 파일 이름만 적는다(docs/AI_CONTRACT.md 2절, ADR-050).
    """
    if "/" in name:
        raise _UnreadableFile(
            f"{name}처럼 폴더를 포함한 이름은 읽지 않습니다. 파일은 zip의 최상위에 두고 "
            "manifest.json에는 파일 이름만 적어야 합니다."
        )
    info = entries.by_name.get(name)
    if info is None:
        raise _UnreadableFile(_missing_reason(name, entries))
    if info.compress_type not in BOUNDED_COMPRESS_TYPES:
        # 열기 전에 거른다. 열고 읽기 시작하면 zipfile이 압축 덩어리를 끝까지 푼다.
        raise _UnreadableFile(
            "지원하지 않는 압축 방식입니다. 압축하지 않거나 deflate로 압축해야 합니다."
        )
    try:
        with archive.open(info) as entry:
            # zipfile은 목차에 적힌 크기에서 잘라 돌려주므로, 1바이트 더 청해도 그보다 많이 풀리지
            # 않는다. 목차가 크기를 작게 적었으면 내용이 잘려 CRC가 맞지 않으므로 BadZipFile이 난다.
            content = entry.read(info.file_size + 1)
    except Exception:
        # zipfile은 깨진 데이터와 맞지 않는 CRC에 BadZipFile과 zlib.error를, 암호가 걸린 항목에
        # RuntimeError를 낸다. 압축 방식은 위에서 이미 걸렀다.
        raise _UnreadableFile(
            "zip에서 꺼낼 수 없습니다. 손상되었거나 지원하지 않는 압축 방식입니다."
        ) from None
    # 목차가 크기를 크게 적었으면 내용이 끝나 적힌 크기보다 덜 풀린다. 그 경우를 여기서 잡는다.
    if len(content) != info.file_size:
        raise _UnreadableFile(
            f"실제로 풀린 크기가 zip의 목차에 적힌 크기({info.file_size:,}바이트)와 다릅니다."
        )
    return content


def _missing_reason(name: str, entries: _Entries) -> str:
    """파일이 묶음의 최상위에 없다는 reason. 폴더 안에 같은 이름이 있으면 그것을 함께 알린다."""
    if name in entries.names_in_folders:
        return f"{name}이(가) 폴더 안에 있습니다. 파일은 zip의 최상위에 두어야 합니다."
    return f"묶음의 최상위에 {name}이(가) 없습니다."


def _decode_utf8(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        raise _UnreadableFile("UTF-8로 읽을 수 없는 바이트가 있습니다.") from None


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"JSON에 없는 값입니다: {name}")


def _parse_json(text: str) -> tuple[bool, object]:
    """JSON으로 읽을 수 있으면 (True, 값), 없으면 (False, None). JSON의 null은 (True, None)이다.

    NaN과 Infinity는 JSON(RFC 8259)에 없으므로, Python의 json이 받아 주어도 JSON이 아닌 것으로 본다.
    너무 깊게 중첩된 값에는 json이 RecursionError를 내므로 그것도 받는다.
    """
    try:
        return True, json.loads(text, parse_constant=_reject_constant)
    except ValueError, RecursionError:
        return False, None


def _parse_json_file(content: bytes) -> object:
    parsed, value = _parse_json(_decode_utf8(content))
    if not parsed:
        raise _UnreadableFile("JSON으로 읽을 수 없습니다.")
    return value


def _parse_jsonl(name: str, text: str) -> tuple[list[JsonLine], list[BundleError]]:
    """줄마다 JSON으로 읽는다. 줄 번호는 첫 줄이 1이며 빈 줄도 센다(app/core/ports.py의 JsonLine).

    줄은 `\\n`에서만 나눈다. str.splitlines()는 JSON 문자열 안에 그대로 올 수 있는 U+2028 같은
    글자에서도 나누기 때문이다. `\\r\\n`의 `\\r`은 JSON이 공백으로 읽는다. 공백뿐인 줄은
    건너뛰고, JSON이 아닌 줄은 그 줄의 오류로 두고 다음 줄을 읽는다.
    """
    lines: list[JsonLine] = []
    errors: list[BundleError] = []
    for line_no, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        parsed, value = _parse_json(line)
        if parsed:
            lines.append(JsonLine(line_no=line_no, value=value))
        else:
            errors.append(
                BundleError(file=name, reason="이 줄을 JSON으로 읽을 수 없습니다.", line_no=line_no)
            )
    return lines, errors


def _parse_vectors(content: bytes) -> list[VectorRow]:
    """Parquet의 id 열과 embedding 열을 행마다 VectorRow로 읽는다. 값은 검사하지 않는다.

    embedding 열은 32비트 실수의 목록이든 64비트 실수의 목록이든 Python의 실수 목록이 된다. 32비트
    실수는 값이 바뀌지 않고 Python의 실수로 옮겨진다. 행마다 값의 목록이어야 벡터로 읽을 수 있으며,
    목록 안의 값이 실수인지, 몇 개인지는 검증 로직이 본다. 값이 null인 행은 embedding이 None인
    행으로 넘긴다. 그 벡터를 장면의 ID와 함께 오류로 올리는 것도 검증 로직의 일이다.
    """
    try:
        # 메모리의 바이트를 그대로 읽는다. 파일시스템을 거치지 않는다.
        parquet = pq.ParquetFile(pa.BufferReader(content))
        column_names = list(parquet.schema_arrow.names)
    except Exception:  # pyarrow는 ArrowInvalid, OSError 등 여러 예외를 낸다.
        raise _UnreadableFile("Parquet 파일로 읽을 수 없습니다.") from None
    missing = [column for column in (ID_COLUMN, EMBEDDING_COLUMN) if column not in column_names]
    if missing:
        raise _UnreadableFile(f"{', '.join(missing)} 열이 없습니다.")
    try:
        table = parquet.read(columns=[ID_COLUMN, EMBEDDING_COLUMN])
        ids: list[object] = list(table.column(ID_COLUMN).to_pylist())
        embeddings: list[object] = list(table.column(EMBEDDING_COLUMN).to_pylist())
    except Exception:
        raise _UnreadableFile("Parquet 파일의 id 열과 embedding 열을 읽을 수 없습니다.") from None

    rows: list[VectorRow] = []
    for row_no, (row_id, embedding) in enumerate(zip(ids, embeddings, strict=True), start=1):
        if embedding is not None and not isinstance(embedding, list):
            raise _UnreadableFile(f"embedding 열의 {row_no}번째 행이 값의 목록이 아닙니다.")
        rows.append(VectorRow(id=row_id, embedding=embedding))
    return rows
