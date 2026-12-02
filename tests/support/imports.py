"""파일이 import하는 모듈을 읽는 도우미.

관리자 기능 폴더(app/admin/)의 의존 방향을 보는 테스트(tests/admin/test_router.py,
tests/admin/test_books_router.py)가 함께 쓴다. 도우미가 지키는 약속은
tests/support/test_imports.py가 본다.
"""

import ast
from pathlib import Path


def imported_modules(path: Path) -> set[str]:
    """파일이 import하는 모듈의 전체 이름. `from a.b import c`는 a.b.c로도 센다."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: 상대 import는 쓰지 않는다"
            assert node.module is not None
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found
