"""음원 저장소를 앱에 넣고 꺼내는 함수(app/core/storage.py)의 테스트 (E5 T5.2.1, ADR-064, ADR-066).

- create_app()은 설정 없이 불려야 하므로, set_object_storage_factory는 설정을 읽지 않고 만드는
  함수만 넣어 둔다.
- get_object_storage는 그 앱에서 처음 불릴 때 넣어 둔 함수로 한 번만 만들고, 다음부터는 같은 객체를
  돌려준다. 음원 저장소의 클라이언트는 만드는 데 시간이 걸리고 요청 사이에 함께 써도 되기 때문이다.
- 두 앱은 서로의 객체를 쓰지 않는다.

넣는 함수는 FakeObjectStorage를 만든다. 테스트는 네트워크에 닿지 않는다.
"""

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.ports import ObjectStorage
from app.core.storage import get_object_storage, set_object_storage_factory
from app.main import create_app
from tests.support.imports import imported_modules
from tests.support.music import FakeObjectStorage
from tests.support.settings import SETTING_ENV_NAMES

REPO_ROOT = Path(__file__).resolve().parents[2]
STORAGE_PATH = REPO_ROOT / "app" / "core" / "storage.py"


class RecordingFactory:
    """부를 때마다 새 FakeObjectStorage를 만들고, 받은 설정과 만든 객체를 부른 순서대로 남긴다."""

    def __init__(self) -> None:
        self.settings: list[Settings] = []
        self.made: list[FakeObjectStorage] = []

    def __call__(self, settings: Settings) -> ObjectStorage:
        self.settings.append(settings)
        storage = FakeObjectStorage()
        self.made.append(storage)
        return storage


def probe_app() -> tuple[FastAPI, list[ObjectStorage]]:
    """GET /probe가 get_object_storage로 받은 객체를 받은 순서대로 남기는 앱과 그 기록."""
    app = FastAPI()
    received: list[ObjectStorage] = []

    @app.get("/probe")
    def probe(storage: Annotated[ObjectStorage, Depends(get_object_storage)]) -> None:
        received.append(storage)

    return app, received


def request_for(app: FastAPI) -> Request:
    """그 앱이 받은 요청. get_object_storage를 경로 없이 직접 부를 때 쓴다."""
    return Request({"type": "http", "app": app})


@pytest.mark.usefixtures("app_env")
def test_factory_is_called_once_on_the_first_request_and_requests_share_the_storage() -> None:
    app, received = probe_app()
    factory = RecordingFactory()
    set_object_storage_factory(app, factory)

    with TestClient(app) as client:
        first = client.get("/probe")
        second = client.get("/probe")

    assert first.status_code == 200
    assert second.status_code == 200
    # 처음 요청에서 한 번만 만들고, 두 요청이 그 같은 객체를 받는다.
    assert len(factory.made) == 1
    assert len(received) == 2
    assert received[0] is factory.made[0]
    assert received[1] is factory.made[0]
    # 그 요청에서 읽은 설정으로 만든다.
    assert len(factory.settings) == 1
    assert factory.settings[0] is get_settings()


@pytest.mark.usefixtures("app_env")
def test_setting_the_factory_and_starting_the_app_do_not_call_the_factory() -> None:
    app, received = probe_app()
    factory = RecordingFactory()

    set_object_storage_factory(app, factory)
    with TestClient(app):
        pass

    assert factory.made == []
    assert received == []


@pytest.fixture
def no_settings_available(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """설정을 읽으려 하면 검증 오류가 나는 상태. 기본값이 없는 DATABASE_URL을 지운다.

    작업 경로를 빈 임시 폴더로 옮겨, 개발자의 `.env.local`에 든 값도 보이지 않게 한다.
    """
    monkeypatch.chdir(tmp_path)
    for name in SETTING_ENV_NAMES:
        # pydantic-settings는 이름의 대소문자를 가리지 않고 읽는다.
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.usefixtures("no_settings_available")
def test_create_app_and_setting_the_factory_do_not_read_settings() -> None:
    # 전제: 이 상태에서는 설정을 읽으려 하면 실패한다. 그래야 아래가 "설정을 읽지 않는다"를 본다.
    with pytest.raises(ValidationError):
        get_settings()

    app = create_app()
    factory = RecordingFactory()
    set_object_storage_factory(app, factory)

    assert factory.made == []


@pytest.mark.usefixtures("app_env")
def test_two_apps_use_their_own_factory_and_their_own_storage() -> None:
    first_app, first_received = probe_app()
    second_app, second_received = probe_app()
    first_factory = RecordingFactory()
    second_factory = RecordingFactory()
    set_object_storage_factory(first_app, first_factory)
    set_object_storage_factory(second_app, second_factory)

    with TestClient(first_app) as first_client, TestClient(second_app) as second_client:
        first_client.get("/probe")
        second_client.get("/probe")
        first_client.get("/probe")
        second_client.get("/probe")

    # 앱마다 자기 함수로 한 번씩 만든다. 나중에 넣은 함수가 앞의 앱의 것을 덮어쓰지 않는다.
    assert len(first_factory.made) == 1
    assert len(second_factory.made) == 1
    first_storage = first_factory.made[0]
    second_storage = second_factory.made[0]
    assert first_storage is not second_storage
    # 앱마다 자기 객체만 받는다. 한 앱이 만든 객체를 다른 앱이 쓰지 않는다.
    assert len(first_received) == 2
    assert all(storage is first_storage for storage in first_received)
    assert len(second_received) == 2
    assert all(storage is second_storage for storage in second_received)


@pytest.mark.usefixtures("app_env")
def test_setting_a_new_factory_drops_the_storage_made_by_the_old_one() -> None:
    app, received = probe_app()
    old_factory = RecordingFactory()
    new_factory = RecordingFactory()
    set_object_storage_factory(app, old_factory)

    with TestClient(app) as client:
        client.get("/probe")
        set_object_storage_factory(app, new_factory)
        client.get("/probe")
        client.get("/probe")

    assert len(old_factory.made) == 1
    assert len(new_factory.made) == 1
    assert received[0] is old_factory.made[0]
    assert received[1] is new_factory.made[0]
    assert received[2] is new_factory.made[0]


@pytest.mark.usefixtures("app_env")
def test_concurrent_first_calls_make_the_storage_only_once() -> None:
    """처음 요청 여럿이 한꺼번에 와도 한 번만 만든다.

    FastAPI는 동기 의존성을 스레드에서 돌리므로, 처음 요청들이 동시에 get_object_storage를 부를 수
    있다.
    """
    app = FastAPI()
    made: list[FakeObjectStorage] = []

    def slow_factory(settings: Settings) -> ObjectStorage:
        # 만드는 동안 다른 스레드가 끼어들 틈을 둔다.
        time.sleep(0.05)
        storage = FakeObjectStorage()
        made.append(storage)
        return storage

    set_object_storage_factory(app, slow_factory)
    callers = 8
    barrier = threading.Barrier(callers)
    results: list[ObjectStorage] = []

    def call() -> None:
        barrier.wait()
        results.append(get_object_storage(request_for(app)))

    threads = [threading.Thread(target=call) for _ in range(callers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert len(made) == 1
    assert len(results) == callers
    assert all(storage is made[0] for storage in results)


@pytest.mark.usefixtures("app_env")
def test_app_without_a_factory_fails_loudly() -> None:
    # 조용히 다른 저장소를 쓰면 어느 저장소를 보았는지 알 수 없다.
    with pytest.raises(RuntimeError, match="set_object_storage_factory"):
        get_object_storage(request_for(FastAPI()))


# storage.py가 import해도 되는 모듈의 맨 앞 이름. app의 모듈은 app.core의 것만 된다. 어댑터(boto3를
# 쓰는 app/adapters/storage.py)와 기능 폴더는 create_app()이 넣는다(docs/ARCHITECTURE.md 8절).
STORAGE_ALLOWED_TOP_MODULES = {"collections", "threading", "fastapi", "app"}


def test_storage_module_imports_neither_adapters_nor_feature_folders() -> None:
    imported = imported_modules(STORAGE_PATH)

    assert {name.split(".")[0] for name in imported} <= STORAGE_ALLOWED_TOP_MODULES
    assert all(name.startswith("app.core.") for name in imported if name.split(".")[0] == "app")
