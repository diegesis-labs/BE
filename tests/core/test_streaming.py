"""스트리밍 서비스의 등록표 (TC-6.1.1, TC-6.1.13, ADR-068, ADR-075).

지정 곡은 가운데의 코드(묶음 검증, 책 저장소, 응답 변환, 위치 알림, 선곡 기록)에서 서비스와 곡 ID의
쌍(StreamingTrackRef)으로만 다룬다. 서비스마다의 필드 이름과 곡 ID의 형식은 등록표
(app/core/streaming.py)에만 있고, 가운데의 코드는 등록표의 기능으로 쌍과 필드를 서로 바꾼다. 그래서
표에 한 줄을 더하면 코드를 고치지 않아도 그 서비스의 필드를 읽고 내야 한다. 이 파일은 그 기능이
표를 따르는지와, 필드 이름이 등록표 밖에 적히지 않는지(TC-6.1.13)를 본다.

가짜 서비스(testcase.md의 머리)는 tests/support/streaming.py의 add_fake_service로 표에 잠시 더한다.
"""

import copy
from pathlib import Path, PurePosixPath
from types import MappingProxyType

import pytest

from app.core import streaming
from app.core.ports import StreamingTrackRef
from app.core.streaming import (
    ReadRefs,
    fields_from_refs,
    read_refs,
    streaming_fields,
    streaming_services,
)
from tests.support.imports import imported_modules
from tests.support.streaming import FAKE_SERVICE, ID1, ID2, add_fake_service, fake_ref

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "app"
STREAMING_PATH = APP_DIR / "core" / "streaming.py"

SPOTIFY_FIELD = "spotify_track_id"


# --- TC-6.1.1: 실제 표 ------------------------------------------------------------------


def test_real_table_has_only_the_spotify_row() -> None:
    entries = streaming_services()

    # 다른 서비스의 줄이나 빈 줄을 미리 넣어 두면 실패해야 한다(ADR-075).
    assert [(entry.service, entry.field) for entry in entries] == [("spotify", SPOTIFY_FIELD)]
    assert streaming_fields() == (SPOTIFY_FIELD,)


@pytest.mark.parametrize("value", [ID1, ID2], ids=["ID1", "ID2"])
def test_spotify_pattern_accepts_22_letters_and_digits(value: str) -> None:
    (entry,) = streaming_services()

    assert entry.track_id_pattern.fullmatch(value) is not None


# 형식은 정규식의 문구가 아니라 동작으로 본다. 끝의 줄바꿈은 `$`로 견주면 받아 주는 값이다.
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(ID1[:-1], id="21-chars"),
        pytest.param(ID1 + "x", id="23-chars"),
        pytest.param(ID1[:5] + "-" + ID1[6:], id="hyphen"),
        pytest.param(ID1[:5] + "_" + ID1[6:], id="underscore"),
        pytest.param("", id="empty"),
        pytest.param(ID1 + "\n", id="trailing-newline"),
    ],
)
def test_spotify_pattern_rejects_other_strings(value: str) -> None:
    (entry,) = streaming_services()

    assert entry.track_id_pattern.fullmatch(value) is None


def test_reads_the_spotify_ref_and_turns_it_back_into_the_field() -> None:
    item = {"title": "Song A", "artist": "Artist A", SPOTIFY_FIELD: ID1}

    read = read_refs(item)

    assert read == ReadRefs(refs=(StreamingTrackRef("spotify", ID1),), invalid_fields=())
    # 사전을 통째로 견준다. 쌍과 필드를 오가며 값이 달라지면 실패해야 한다.
    assert fields_from_refs(read.refs) == {SPOTIFY_FIELD: ID1}


@pytest.mark.parametrize(
    "item",
    [
        pytest.param({"title": "Song B"}, id="missing"),
        pytest.param({"title": "Song B", SPOTIFY_FIELD: None}, id="null"),
    ],
)
def test_missing_or_null_field_has_no_ref_and_is_not_an_error(item: dict[str, object]) -> None:
    assert read_refs(item) == ReadRefs(refs=(), invalid_fields=())


def test_no_refs_turn_into_every_field_with_none() -> None:
    # 값이 없다고 키를 빼면 실패해야 한다. 빈 사전은 이 사전과 같지 않다.
    assert fields_from_refs(()) == {SPOTIFY_FIELD: None}


class _StrIsId:
    """str()로 바꾸면 ID1이 되는, 문자열이 아닌 값.

    문자열이 아닌 값을 str()로 바꿔 견주는 구현은 이 값을 받아 버린다.
    """

    def __str__(self) -> str:
        return ID1


SPOTIFY_URL = "https://open.spotify.com/track/" + ID1


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(SPOTIFY_URL, id="url"),
        pytest.param(SPOTIFY_URL + "?si=1a2b", id="url-with-query"),
        pytest.param("spotify:track:" + ID1, id="uri"),
        pytest.param(ID1[:-1], id="21-chars"),
        pytest.param(ID1 + "x", id="23-chars"),
        pytest.param(ID1[:5] + "-" + ID1[6:], id="hyphen"),
        pytest.param(ID1[:5] + "_" + ID1[6:], id="underscore"),
        pytest.param("", id="empty"),
        pytest.param(" " + ID1, id="leading-space"),
        pytest.param(ID1 + " ", id="trailing-space"),
        pytest.param(ID1 + "\t", id="trailing-tab"),
        pytest.param(ID1 + "\n", id="trailing-newline"),
        pytest.param(123, id="int"),
        pytest.param(True, id="true"),
        pytest.param([ID1], id="list"),
        pytest.param({"id": ID1}, id="object"),
        pytest.param(_StrIsId(), id="non-string-whose-str-is-id1"),
    ],
)
def test_value_out_of_the_format_is_an_invalid_field_without_a_ref(value: object) -> None:
    read = read_refs({"title": "Song A", "artist": "Artist A", SPOTIFY_FIELD: value})

    assert read == ReadRefs(refs=(), invalid_fields=(SPOTIFY_FIELD,))


@pytest.mark.parametrize("value", [ID1, ID2], ids=["ID1", "ID2"])
def test_round_trip_keeps_every_character(value: str) -> None:
    # 공백을 떼거나, 대소문자를 바꾸거나, 다른 글자로 고쳐 담으면 실패해야 한다.
    (ref,) = read_refs({SPOTIFY_FIELD: value}).refs

    assert ref.track_id == value
    assert fields_from_refs((ref,))[SPOTIFY_FIELD] == value


def test_keys_not_in_the_table_are_not_read() -> None:
    item = {"title": "Song A", "artist": "Artist A", "fake_track_id": "x", "other": 1}

    assert read_refs(item) == ReadRefs(refs=(), invalid_fields=())


def test_read_refs_does_not_change_the_item() -> None:
    item: dict[str, object] = {
        "title": "Song A",
        "artist": None,
        SPOTIFY_FIELD: ID1,
        "extra": [ID2, {"nested": ID1}],
    }
    snapshot = copy.deepcopy(item)

    read_refs(item)
    # 바꿀 수 없는 Mapping도 받는다. 받은 값에 쓰면 여기서 예외가 난다.
    read_refs(MappingProxyType(item))

    assert item == snapshot


# --- 표를 따른다 (ADR-075) ---------------------------------------------------------------


def test_all_four_functions_follow_a_row_added_to_the_table_and_its_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    add_fake_service(monkeypatch)

    assert streaming_services()[-1] == FAKE_SERVICE
    assert streaming_fields() == (SPOTIFY_FIELD, "fake_track_id")
    # 사전의 키 순서를 표와 반대로 둔다. 쌍은 표의 순서대로 담긴다.
    assert read_refs({"fake_track_id": "f123", SPOTIFY_FIELD: ID1}) == ReadRefs(
        refs=(StreamingTrackRef("spotify", ID1), fake_ref("f123")), invalid_fields=()
    )
    assert read_refs({"fake_track_id": "x"}) == ReadRefs(refs=(), invalid_fields=("fake_track_id",))
    assert read_refs({"fake_track_id": "x", SPOTIFY_FIELD: ID1 + "\n"}) == ReadRefs(
        refs=(), invalid_fields=(SPOTIFY_FIELD, "fake_track_id")
    )
    assert list(fields_from_refs((fake_ref("f123"),)).items()) == [
        (SPOTIFY_FIELD, None),
        ("fake_track_id", "f123"),
    ]
    # 받은 쌍의 순서와 상관없이 표의 순서로 낸다.
    reversed_refs = (fake_ref("f123"), StreamingTrackRef("spotify", ID2))
    assert list(fields_from_refs(reversed_refs).items()) == [
        (SPOTIFY_FIELD, ID2),
        ("fake_track_id", "f123"),
    ]

    monkeypatch.undo()

    assert [entry.service for entry in streaming_services()] == ["spotify"]
    assert streaming_fields() == (SPOTIFY_FIELD,)
    assert read_refs({"fake_track_id": "f123"}) == ReadRefs(refs=(), invalid_fields=())
    # 표에 없는 서비스의 쌍은 결과에 담지 않고 예외도 던지지 않는다.
    assert fields_from_refs((fake_ref("f123"),)) == {SPOTIFY_FIELD: None}


# --- 의존 -------------------------------------------------------------------------------

# streaming.py가 import해도 되는 모듈의 맨 앞 이름. 표와 네 함수는 순수하므로 표준 라이브러리 가운데
# 선언과 정규식에 쓰는 것과, 쌍을 선언한 app.core.ports만 쓴다.
STREAMING_ALLOWED_TOP_MODULES = {"re", "collections", "dataclasses", "typing", "app"}


def test_streaming_module_imports_only_ports_and_declaration_modules() -> None:
    imported = imported_modules(STREAMING_PATH)
    app_modules = {name for name in imported if name.split(".")[0] == "app"}

    assert {name.split(".")[0] for name in imported} <= STREAMING_ALLOWED_TOP_MODULES
    assert app_modules
    assert all(
        name == "app.core.ports" or name.startswith("app.core.ports.") for name in app_modules
    )


def test_table_is_the_module_variable() -> None:
    # 뒤의 step의 테스트는 이 변수를 바꿔 끼운다. 함수가 다른 곳의 값을 읽으면 바꿔 끼워도
    # 따르지 않는다.
    assert streaming_services() is streaming.STREAMING_SERVICES


# --- TC-6.1.13: 필드 이름을 적는 곳 --------------------------------------------------------


def field_name_is_allowed(relative: PurePosixPath) -> bool:
    """app/ 기준의 경로가 서비스의 필드 이름을 적어도 되는 파일인가.

    등록표(core/streaming.py), 응답 형식을 선언하는 파일(이름이 schemas.py로 끝나는 파일), 테이블의
    열을 선언하는 파일(이름이 정확히 models.py인 파일)뿐이다(E6 못 박을 것, ADR-075).
    """
    if relative == PurePosixPath("core/streaming.py"):
        return True
    return relative.name.endswith("schemas.py") or relative.name == "models.py"


def files_naming_the_field(app_dir: Path) -> list[str]:
    """app_dir 아래의 Python 파일 가운데 내용에 필드 이름이 든 것. app_dir 기준의 경로이며 정렬한다.

    주석과 독스트링에 적은 것도 센다. 파일의 내용을 글자 그대로 찾기 때문이다.
    """
    return sorted(
        path.relative_to(app_dir).as_posix()
        for path in app_dir.rglob("*.py")
        if SPOTIFY_FIELD in path.read_text(encoding="utf-8")
    )


def misplaced_field_names(app_dir: Path) -> list[str]:
    """필드 이름을 적어서는 안 되는데 적은 파일. app_dir 기준의 경로이며 정렬한다."""
    return [
        relative
        for relative in files_naming_the_field(app_dir)
        if not field_name_is_allowed(PurePosixPath(relative))
    ]


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def test_field_name_finder_catches_every_misplaced_file(tmp_path: Path) -> None:
    # 찾는 함수가 놓치면 검증이나 저장소에 필드 이름을 적어도 아래의 실제 검사가 초록이 된다.
    field = SPOTIFY_FIELD
    _write(tmp_path, "admin/validation.py", f"x = 1  # {field}\n")
    _write(tmp_path, "books/repository.py", f'KEY = "{field}"\n')
    _write(tmp_path, "core/models_extra.py", f'COLUMN = "{field}"\n')
    _write(tmp_path, "books/streaming.py", f'FIELD = "{field}"\n')
    _write(tmp_path, "admin/books_schemas.py", f"{field}: str | None\n")
    _write(tmp_path, "music/models.py", f'COLUMN = "{field}"\n')
    _write(tmp_path, "core/streaming.py", f'FIELD = "{field}"\n')
    _write(tmp_path, "admin/router.py", "x = 1\n")

    assert files_naming_the_field(tmp_path) == [
        "admin/books_schemas.py",
        "admin/validation.py",
        "books/repository.py",
        "books/streaming.py",
        "core/models_extra.py",
        "core/streaming.py",
        "music/models.py",
    ]
    assert misplaced_field_names(tmp_path) == [
        "admin/validation.py",
        "books/repository.py",
        "books/streaming.py",
        "core/models_extra.py",
    ]


def test_field_name_is_written_only_in_the_registry_schemas_and_models() -> None:
    named = files_naming_the_field(APP_DIR)

    # 하나도 읽지 못하면 이 검사는 언제나 초록이다. 읽어야 할 파일이 있고, 등록표에는 이름이 있다.
    assert (APP_DIR / "admin" / "validation.py").is_file()
    assert (APP_DIR / "books" / "repository.py").is_file()
    assert "core/streaming.py" in named
    assert "admin/validation.py" not in named
    assert "books/repository.py" not in named
    assert misplaced_field_names(APP_DIR) == []


# --- TC-6.1.13: 의존의 방향 ---------------------------------------------------------------

_SPOTIFY_MODULES = ("app.spotify", "app.adapters.spotify")
# 폴더(app/ 기준)마다 그 아래의 모듈이 import하면 안 되는 패키지(ADR-075). 폴더가 아직 없으면 훑을
# 파일이 없을 뿐이며, 뒤의 step이 폴더를 만들면 고치지 않아도 그 아래의 파일을 훑는다.
FORBIDDEN_IMPORTS: dict[str, tuple[str, ...]] = {
    "core": _SPOTIFY_MODULES,
    "books": _SPOTIFY_MODULES,
    "admin": _SPOTIFY_MODULES,
    "recommendation": _SPOTIFY_MODULES,
    "spotify": ("app.recommendation",),
}


def is_within(name: str, package: str) -> bool:
    """name이 package이거나 그 아래의 이름인가. app.spotifyx는 app.spotify의 아래가 아니다."""
    return name == package or name.startswith(f"{package}.")


def ruled_modules(app_dir: Path) -> dict[str, tuple[str, ...]]:
    """규칙이 걸린 모듈(app_dir 기준의 경로)과 그 모듈이 import하면 안 되는 패키지."""
    return {
        path.relative_to(app_dir).as_posix(): forbidden
        for folder, forbidden in FORBIDDEN_IMPORTS.items()
        for path in sorted((app_dir / folder).rglob("*.py"))
    }


def forbidden_imports(app_dir: Path) -> dict[str, set[str]]:
    """규칙을 어긴 모듈과 그 모듈이 import한, 금지된 패키지 아래의 이름.

    `from app.adapters import spotify`는 app.adapters.spotify로, `from app import spotify`는
    app.spotify로 센다(tests/support/imports.py의 imported_modules).
    """
    found: dict[str, set[str]] = {}
    for relative, forbidden in ruled_modules(app_dir).items():
        names = {
            name
            for name in imported_modules(app_dir / relative)
            if any(is_within(name, package) for package in forbidden)
        }
        if names:
            found[relative] = names
    return found


def test_forbidden_import_finder_catches_every_crossing(tmp_path: Path) -> None:
    # 찾는 함수가 놓치면 위치 알림이나 책 폴더가 Spotify 모듈을 가져와도 아래의 실제 검사가
    # 초록이 된다.
    _write(tmp_path, "recommendation/service.py", "from app.spotify.service import X\n")
    _write(tmp_path, "admin/x.py", "from app.adapters import spotify\n")
    _write(tmp_path, "books/y.py", "from app import spotify\n")
    _write(tmp_path, "spotify/service.py", "import app.recommendation.service\n")
    _write(tmp_path, "spotify/router.py", "from app.core.ports import X\n")
    _write(tmp_path, "core/z.py", "from app.adapters.storage import X\n")
    _write(tmp_path, "books/w.py", "import app.spotifyish\n")

    assert forbidden_imports(tmp_path) == {
        "recommendation/service.py": {"app.spotify.service", "app.spotify.service.X"},
        "admin/x.py": {"app.adapters.spotify"},
        "books/y.py": {"app.spotify"},
        "spotify/service.py": {"app.recommendation.service"},
    }


def test_no_module_imports_across_the_streaming_boundary() -> None:
    scanned = ruled_modules(APP_DIR)

    # 경로가 틀려 아무 파일도 훑지 않고 초록이 되는 것을 막는다. 지금 있는 세 폴더를 실제로 훑는다.
    # app/recommendation/과 app/spotify/는 있든 없든 상관없다.
    assert {"core/ports.py", "books/repository.py", "admin/validation.py"} <= set(scanned)
    assert forbidden_imports(APP_DIR) == {}
