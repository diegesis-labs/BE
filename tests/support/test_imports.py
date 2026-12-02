"""import를 읽는 도우미(tests/support/imports.py)가 지키는 약속.

도우미가 import를 놓치면 의존 방향의 테스트가 그 import를 보지 못해 초록이 된다. 그래서 import의
세 모양(모듈 import, from import, 함수 안의 import)을 모두 읽는지 여기서 본다.
"""

from pathlib import Path

import pytest

from tests.support.imports import imported_modules


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import app.books.repository", {"app.books.repository"}),
        ("from app.books import repository", {"app.books", "app.books.repository"}),
        (
            "def f():\n    from app.adapters.bundle import ZipBundleReader\n",
            {"app.adapters.bundle", "app.adapters.bundle.ZipBundleReader"},
        ),
    ],
)
def test_import_detector(tmp_path: Path, source: str, expected: set[str]) -> None:
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")

    assert imported_modules(path) == expected
