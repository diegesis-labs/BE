"""반응 기록의 요청 형식(app/playback/schemas.py)의 import(docs/backlog/epic-7/testcase.md의
TC-7.3.14).

형식이 받는 값과 거절하는 값은 경로에 요청을 보내 tests/playback/test_router.py(TC-7.3.5)가 본다. 이
파일은 의존 방향만 본다. 의존 방향은 docs/ARCHITECTURE.md 8절과 ADR-078이 정한다.
"""

from pathlib import Path

from tests.playback.test_models import other_folders_imported_by
from tests.support.imports import imported_modules

SCHEMAS_PATH = Path(__file__).resolve().parents[2] / "app" / "playback" / "schemas.py"


def test_schemas_file_does_not_import_other_folders() -> None:
    """TC-7.3.14. app/playback/schemas.py는 다른 기능 폴더, app/spotify/, app/adapters/를 import하지
    않는다."""
    # 전제: 도우미가 이 파일의 import를 찾는다.
    assert "app.core.ports" in imported_modules(SCHEMAS_PATH)
    assert other_folders_imported_by(SCHEMAS_PATH) == []
