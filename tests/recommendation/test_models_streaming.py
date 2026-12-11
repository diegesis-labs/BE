"""선곡 기록의 모델(app/recommendation/models.py)이 등록표를 따르는지와 그 모듈의 의존 (TC-6.4.13).

등록표(app/core/streaming.py)의 필드마다 같은 이름의 열이 recommendations에 있어야 한다. 저장소는
등록표의 필드를 그대로 열 이름으로 담으므로, 표에 줄을 더하면서 열을 더하지 않으면 그 서비스의 ID를
담을 곳이 없다(ADR-075). 위치 알림 응답의 track 형식이 같은 필드를 가지는지는 그 형식을 만드는
step이 본다.

데이터베이스를 쓰지 않는다.
"""

from pathlib import Path

import pytest

from app.core.streaming import streaming_fields
from app.recommendation.models import RecommendationModel
from tests.support.imports import imported_modules
from tests.support.streaming import FAKE_SERVICE, add_fake_service

MODELS_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "models.py"


def fields_without_a_column() -> tuple[str, ...]:
    """등록표의 필드 가운데 recommendations에 같은 이름의 열이 없는 것. 표의 순서다.

    부를 때마다 등록표를 읽는다. 필드 이름을 글자로 적어 찾지 않는다.
    """
    columns = set(RecommendationModel.__table__.columns.keys())
    return tuple(field for field in streaming_fields() if field not in columns)


def test_every_registry_field_has_a_column_and_a_row_without_one_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """찾는 함수가 놓치지 않는다는 것을 가짜 서비스로 먼저 확인한다.

    가짜 서비스의 필드(fake_track_id)는 이 테이블에 없으므로 표에 더하면 그 이름이 나와야 한다. 표를
    되돌리면 다시 비어 있다.
    """
    # 전제: 표에 필드가 있다. 표가 비어 있으면 아래의 검사는 언제나 초록이다.
    assert streaming_fields()

    before = fields_without_a_column()
    with monkeypatch.context() as scoped:
        add_fake_service(scoped)
        with_fake = fields_without_a_column()
    after = fields_without_a_column()

    assert before == ()
    assert with_fake == (FAKE_SERVICE.field,)
    assert with_fake == ("fake_track_id",)
    assert after == ()


def test_models_module_imports_only_the_common_base_from_app() -> None:
    """기능 폴더는 서로 import하지 않는다. 외래 키는 테이블의 이름으로 가리킨다.

    docs/ARCHITECTURE.md 8절.
    """
    app_modules = {name for name in imported_modules(MODELS_PATH) if name.split(".")[0] == "app"}

    assert app_modules
    assert all(name.startswith("app.core.models") for name in app_modules), app_modules
