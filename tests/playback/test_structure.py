"""반응 기록의 폴더 구조와 의존 방향(docs/backlog/epic-7/testcase.md의 TC-7.3.14).

app/playback/과 app/recommendation/, app/music/의 파일의 import와 내용을 읽어 본다. 의존 방향은
docs/ARCHITECTURE.md 8절과 ADR-078이, 서비스의 이름을 적는 곳은 ADR-075가, playback_events를 넣기만
하는 것은 ADR-077이 정한다. Epic 6의 TC-6.1.13(tests/core/test_streaming.py)은 고치지 않고 함께
돌린다.

- import는 tests/support/imports.py의 imported_modules로 읽는다. `from a.b import c`는 a.b.c로도
  센다.
- playback_events를 고치거나 지우는 코드는 독스트링과 주석을 뺀 코드에서 찾는다. 약속을 적은
  독스트링과 주석이 걸리지 않게 하되, text("…")에 담은 SQL 문자열은 그대로 본다.
"""

import ast
import io
import re
import tokenize
from pathlib import Path

from tests.support.imports import imported_modules

APP_DIR = Path(__file__).resolve().parents[2] / "app"
PLAYBACK_DIR = APP_DIR / "playback"
RECOMMENDATION_DIR = APP_DIR / "recommendation"
MUSIC_DIR = APP_DIR / "music"

# app/playback/의 층 파일. 경로 파일(router.py)은 다른 폴더의 저장소를 import하므로 넣지 않는다.
PLAYBACK_LAYERS = ("models.py", "repository.py", "service.py", "schemas.py")
# app/playback/의 층 파일이 import하지 않는 다른 기능 폴더와 어댑터.
OTHER_FOLDERS = (
    "app.auth",
    "app.books",
    "app.music",
    "app.recommendation",
    "app.admin",
    "app.spotify",
    "app.adapters",
)
# app.playback을 import하지 않는 app/recommendation/의 파일. 경로 파일(router.py)은 위치 알림의
# 표시(step 7)에서 app.playback.repository를 import하므로 넣지 않는다.
RECOMMENDATION_LAYERS = ("models.py", "repository.py", "service.py", "scene_choice.py")

# playback_events의 행을 고치거나 지우는 코드의 꼴. 공백과 줄바꿈이 끼어도 잡는다.
_CHANGES_PLAYBACK_EVENTS = re.compile(
    r"\b(?:update|delete)\s*\(\s*PlaybackEventModel\b"
    r"|\bPlaybackEventModel\s*\.\s*__table__\s*\.\s*(?:update|delete)\b"
    r"|\bUPDATE\s+playback_events\b"
    r"|\bDELETE\s+FROM\s+playback_events\b",
    re.IGNORECASE,
)


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(f"{package}.")


def app_modules(path: Path) -> set[str]:
    """파일이 import하는 app/의 모듈."""
    return {name for name in imported_modules(path) if is_within(name, "app")}


# --- import --------------------------------------------------------------------------


def test_service_imports_only_the_common_layer() -> None:
    """TC-7.3.14. app/playback/service.py가 import하는 app/의 모듈은 모두 app.core. 아래다."""
    found = app_modules(PLAYBACK_DIR / "service.py")

    # 전제: 실제로 포트를 가져온다.
    assert "app.core.ports" in found
    assert sorted(name for name in found if not name.startswith("app.core.")) == []


def test_playback_layers_do_not_import_other_folders() -> None:
    """TC-7.3.14. app/playback/의 층 파일은 다른 기능 폴더와 app/adapters/를 import하지 않는다."""
    for file_name in PLAYBACK_LAYERS:
        path = PLAYBACK_DIR / file_name
        assert path.is_file(), path
        imported = app_modules(path)
        for folder in OTHER_FOLDERS:
            assert not [name for name in imported if is_within(name, folder)], (file_name, folder)


def test_recommendation_and_music_do_not_import_playback() -> None:
    """TC-7.3.14. app/recommendation/의 층 파일과 app/music/의 모든 파일은 app.playback을 import하지
    않는다.
    """
    paths = [RECOMMENDATION_DIR / name for name in RECOMMENDATION_LAYERS]
    music_paths = sorted(MUSIC_DIR.rglob("*.py"))
    # 전제: 볼 파일이 있다.
    assert all(path.is_file() for path in paths), paths
    assert MUSIC_DIR / "repository.py" in music_paths
    for path in [*paths, *music_paths]:
        imported = app_modules(path)
        assert not [name for name in imported if is_within(name, "app.playback")], path


# --- 서비스의 이름 -----------------------------------------------------------------------


def test_only_the_models_file_in_playback_names_spotify() -> None:
    """TC-7.3.14. app/playback/에서 spotify라는 글자가 있는 파일은 models.py뿐이다.

    대소문자를 가리지 않고, 주석과 독스트링도 본다.
    """
    files = sorted(path.relative_to(PLAYBACK_DIR).as_posix() for path in PLAYBACK_DIR.rglob("*.py"))
    naming = [
        name
        for name in files
        if "spotify" in (PLAYBACK_DIR / name).read_text(encoding="utf-8").lower()
    ]

    # 전제: 이 폴더의 다섯 파일이 모두 있다.
    assert {"models.py", "repository.py", "router.py", "schemas.py", "service.py"} <= set(files)
    assert naming == ["models.py"]


# --- playback_events를 고치는 코드 ----------------------------------------------------------


def _docstring_starts(tree: ast.Module) -> set[tuple[int, int]]:
    """모듈, 클래스, 함수의 독스트링이 시작하는 (줄, 칸)."""
    starts: set[tuple[int, int]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            starts.add((first.lineno, first.col_offset))
    return starts


def code_without_docs(source: str) -> str:
    """독스트링과 주석을 뺀 코드. 토큰을 공백 하나로 잇는다.

    독스트링의 위치는 ast로, 주석은 tokenize로 찾는다. 독스트링이 아닌 문자열(text("…")에 담은 SQL
    등)은 그대로 남긴다.
    """
    docstrings = _docstring_starts(ast.parse(source))
    kept: list[str] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and token.start in docstrings:
            continue
        kept.append(token.string)
    return " ".join(kept)


def changes_playback_events(source: str) -> list[str]:
    """source의 코드(독스트링과 주석 제외)에서 playback_events를 고치거나 지우는 꼴을 찾는다."""
    return [
        match.group(0) for match in _CHANGES_PLAYBACK_EVENTS.finditer(code_without_docs(source))
    ]


def test_changes_playback_events_finds_the_code_and_skips_docs() -> None:
    """판정 함수가 고치는 코드를 잡고, 독스트링과 주석은 보지 않는다.

    이 함수가 꼴을 놓치면 아래의 app/ 검사는 그런 코드가 있어도 초록이 된다.
    """
    caught = [
        "stmt = delete(PlaybackEventModel).where(PlaybackEventModel.id == event_id)\n",
        "stmt = update(\n    PlaybackEventModel\n).values(type='x')\n",
        "stmt = PlaybackEventModel.__table__.update().values(type='x')\n",
        "stmt = PlaybackEventModel.__table__.delete()\n",
        'await session.execute(text("UPDATE playback_events SET type = :t"))\n',
        "await session.execute(text('delete from playback_events where id = :id'))\n",
        'def remove():\n    """지운다."""\n    return text("DELETE FROM playback_events")\n',
        'sql = f"UPDATE playback_events SET position_ms = {value}"\n',
    ]
    skipped = [
        '"""UPDATE playback_events와 delete(PlaybackEventModel)를 하지 않는다."""\n',
        "# delete(PlaybackEventModel)도 UPDATE playback_events도 쓰지 않는다.\nx = 1\n",
        'class Repo:\n    """PlaybackEventModel.__table__.delete()를 부르지 않는다."""\n',
        (
            "async def add(self):\n"
            '    """DELETE FROM playback_events는 보내지 않는다."""\n'
            "    await self._session.execute(insert(PlaybackEventModel).values())\n"
        ),
        "stmt = insert(PlaybackEventModel).values(type='liked')\n",
        "stmt = delete(LikeModel).where(LikeModel.user_id == user_id)\n",
        'await session.execute(text("DELETE FROM likes WHERE user_id = :u"))\n',
    ]

    for source in caught:
        assert changes_playback_events(source), source
    for source in skipped:
        assert changes_playback_events(source) == [], source


def test_app_has_no_code_that_changes_playback_events() -> None:
    """TC-7.3.14. app/ 아래의 파이썬 파일 어디에도 playback_events의 행을 고치거나 지우는 코드가
    없다.

    playback_events는 넣기만 한다(ADR-077).
    """
    paths = sorted(APP_DIR.rglob("*.py"))
    # 전제: 반응을 넣는 저장소가 검사 대상에 있고, 그 파일의 독스트링이 이 테이블을 고치지 않는다는
    # 약속을 적고 있다. 독스트링을 빼지 않으면 그 약속이 걸린다.
    repository = PLAYBACK_DIR / "repository.py"
    assert repository in paths
    assert "playback_events를 고치거나 지우는" in repository.read_text(encoding="utf-8")

    found = {
        path.relative_to(APP_DIR).as_posix(): changes
        for path in paths
        if (changes := changes_playback_events(path.read_text(encoding="utf-8")))
    }

    assert found == {}
