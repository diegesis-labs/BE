"""Spotify 연결의 두 어댑터 포트를 앱에 넣고 꺼내는 함수(app/core/spotify.py)의 테스트.

E6 T6.6.2, ADR-029, ADR-073. 음원 저장소의 같은 함수(app/core/storage.py,
tests/core/test_storage.py)와 같은 약속을 SpotifyProvider와 TokenCipher 각각에 대해 본다.

- create_app()은 설정 없이 불려야 하므로, 두 set_…_factory는 설정을 읽지 않고 만드는 함수만 넣어
  둔다.
- 두 get_…은 그 앱에서 처음 불릴 때 넣어 둔 함수로 한 번만 만들고, 다음부터는 같은 객체를
  돌려준다.
- 두 앱은 서로의 객체를 쓰지 않고, 두 포트는 서로의 자리를 쓰지 않는다. 한쪽의 함수만 넣은 앱에서
  다른 쪽을 꺼내면 실패한다.

넣는 함수는 tests/support/spotify.py의 가짜를 만든다. 테스트는 네트워크에 닿지 않는다.
"""

import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.spotify import (
    get_spotify_provider,
    get_token_cipher,
    set_spotify_provider_factory,
    set_token_cipher_factory,
)
from app.main import create_app
from tests.support.imports import imported_modules
from tests.support.settings import SETTING_ENV_NAMES
from tests.support.spotify import FakeSpotifyProvider, FakeTokenCipher

REPO_ROOT = Path(__file__).resolve().parents[2]
CORE_DIR = REPO_ROOT / "app" / "core"
SPOTIFY_PATH = CORE_DIR / "spotify.py"


@dataclass(frozen=True)
class Slot:
    """앱에 넣고 꺼내는 포트 하나의 함수들.

    set_factory는 만드는 함수를 넣고, get은 요청을 받은 앱에서 꺼낸다. make는 그 포트의 가짜를
    새로 만들고, setter는 넣어 둔 함수가 없을 때 오류가 알려야 하는 함수의 이름이다. 두 포트를 한
    테스트로 돌리므로 만드는 함수가 돌려주는 타입은 Any로 둔다. 실제 타입은 각 가짜가 포트를
    만족하는지 보는 tests/core/test_ports.py가 확인한다.
    """

    name: str
    set_factory: Callable[[FastAPI, Callable[[Settings], Any]], None]
    get: Callable[[Request], object]
    make: Callable[[], Any]
    setter: str


PROVIDER = Slot(
    name="spotify_provider",
    set_factory=set_spotify_provider_factory,
    get=get_spotify_provider,
    make=FakeSpotifyProvider,
    setter="set_spotify_provider_factory",
)
CIPHER = Slot(
    name="token_cipher",
    set_factory=set_token_cipher_factory,
    get=get_token_cipher,
    make=FakeTokenCipher,
    setter="set_token_cipher_factory",
)
SLOTS = [PROVIDER, CIPHER]
slots = pytest.mark.parametrize("slot", SLOTS, ids=[slot.name for slot in SLOTS])


class RecordingFactory:
    """부를 때마다 그 포트의 새 가짜를 만들고, 받은 설정과 만든 객체를 부른 순서대로 남긴다."""

    def __init__(self, slot: Slot) -> None:
        self.slot = slot
        self.settings: list[Settings] = []
        self.made: list[object] = []

    def __call__(self, settings: Settings) -> Any:
        self.settings.append(settings)
        made = self.slot.make()
        self.made.append(made)
        return made


def probe_app(slot: Slot) -> tuple[FastAPI, list[object]]:
    """GET /probe가 slot.get으로 받은 객체를 받은 순서대로 남기는 앱과 그 기록."""
    app = FastAPI()
    received: list[object] = []

    @app.get("/probe")
    def probe(made: Annotated[object, Depends(slot.get)]) -> None:
        received.append(made)

    return app, received


def request_for(app: FastAPI) -> Request:
    """그 앱이 받은 요청. 두 get_…을 경로 없이 직접 부를 때 쓴다."""
    return Request({"type": "http", "app": app})


@slots
@pytest.mark.usefixtures("app_env")
def test_factory_is_called_once_on_the_first_request_and_requests_share_the_object(
    slot: Slot,
) -> None:
    app, received = probe_app(slot)
    factory = RecordingFactory(slot)
    slot.set_factory(app, factory)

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


@slots
@pytest.mark.usefixtures("app_env")
def test_setting_the_factory_and_starting_the_app_do_not_call_the_factory(slot: Slot) -> None:
    app, received = probe_app(slot)
    factory = RecordingFactory(slot)

    slot.set_factory(app, factory)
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
def test_create_app_and_setting_both_factories_do_not_read_settings() -> None:
    # 전제: 이 상태에서는 설정을 읽으려 하면 실패한다. 그래야 아래가 "설정을 읽지 않는다"를 본다.
    with pytest.raises(ValidationError):
        get_settings()

    app = create_app()
    provider_factory = RecordingFactory(PROVIDER)
    cipher_factory = RecordingFactory(CIPHER)
    set_spotify_provider_factory(app, provider_factory)
    set_token_cipher_factory(app, cipher_factory)

    assert provider_factory.made == []
    assert cipher_factory.made == []


@slots
@pytest.mark.usefixtures("app_env")
def test_two_apps_use_their_own_factory_and_their_own_object(slot: Slot) -> None:
    first_app, first_received = probe_app(slot)
    second_app, second_received = probe_app(slot)
    first_factory = RecordingFactory(slot)
    second_factory = RecordingFactory(slot)
    slot.set_factory(first_app, first_factory)
    slot.set_factory(second_app, second_factory)

    with TestClient(first_app) as first_client, TestClient(second_app) as second_client:
        first_client.get("/probe")
        second_client.get("/probe")
        first_client.get("/probe")
        second_client.get("/probe")

    # 앱마다 자기 함수로 한 번씩 만든다. 나중에 넣은 함수가 앞의 앱의 것을 덮어쓰지 않는다.
    assert len(first_factory.made) == 1
    assert len(second_factory.made) == 1
    first_made = first_factory.made[0]
    second_made = second_factory.made[0]
    assert first_made is not second_made
    # 앱마다 자기 객체만 받는다. 한 앱이 만든 객체를 다른 앱이 쓰지 않는다.
    assert len(first_received) == 2
    assert all(made is first_made for made in first_received)
    assert len(second_received) == 2
    assert all(made is second_made for made in second_received)


@slots
@pytest.mark.usefixtures("app_env")
def test_setting_a_new_factory_drops_the_object_made_by_the_old_one(slot: Slot) -> None:
    app, received = probe_app(slot)
    old_factory = RecordingFactory(slot)
    new_factory = RecordingFactory(slot)
    slot.set_factory(app, old_factory)

    with TestClient(app) as client:
        client.get("/probe")
        slot.set_factory(app, new_factory)
        client.get("/probe")
        client.get("/probe")

    assert len(old_factory.made) == 1
    assert len(new_factory.made) == 1
    assert received[0] is old_factory.made[0]
    assert received[1] is new_factory.made[0]
    assert received[2] is new_factory.made[0]


@slots
@pytest.mark.usefixtures("app_env")
def test_concurrent_first_calls_make_the_object_only_once(slot: Slot) -> None:
    """처음 요청 여럿이 한꺼번에 와도 한 번만 만든다.

    FastAPI는 동기 의존성을 스레드에서 돌리므로, 처음 요청들이 동시에 get_…을 부를 수 있다.
    """
    app = FastAPI()
    made: list[object] = []

    def slow_factory(settings: Settings) -> Any:
        # 만드는 동안 다른 스레드가 끼어들 틈을 둔다.
        time.sleep(0.05)
        new = slot.make()
        made.append(new)
        return new

    slot.set_factory(app, slow_factory)
    callers = 8
    barrier = threading.Barrier(callers)
    results: list[object] = []

    def call() -> None:
        barrier.wait()
        results.append(slot.get(request_for(app)))

    threads = [threading.Thread(target=call) for _ in range(callers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert len(made) == 1
    assert len(results) == callers
    assert all(result is made[0] for result in results)


@slots
@pytest.mark.usefixtures("app_env")
def test_app_without_a_factory_fails_loudly(slot: Slot) -> None:
    # 조용히 다른 것을 쓰면 어느 구현체를 보았는지 알 수 없다.
    with pytest.raises(RuntimeError, match=slot.setter):
        slot.get(request_for(FastAPI()))


@pytest.mark.parametrize(
    ("given", "missing"),
    [(PROVIDER, CIPHER), (CIPHER, PROVIDER)],
    ids=["only-provider", "only-cipher"],
)
@pytest.mark.usefixtures("app_env")
def test_an_app_with_only_one_factory_fails_for_the_other_port(given: Slot, missing: Slot) -> None:
    """두 포트는 따로 넣고 따로 담아 둔다. 한쪽의 함수만 넣은 앱에서 다른 쪽을 꺼내면 실패한다.

    넣은 쪽을 꺼내기 전과 꺼낸 뒤 모두 본다. 두 포트가 담아 두는 자리를 함께 쓰면, 넣은 쪽이 만든
    객체를 다른 쪽이 돌려준다.
    """
    app = FastAPI()
    factory = RecordingFactory(given)
    given.set_factory(app, factory)

    with pytest.raises(RuntimeError, match=missing.setter):
        missing.get(request_for(app))

    made = given.get(request_for(app))
    assert made is factory.made[0]
    assert isinstance(made, type(given.make()))

    with pytest.raises(RuntimeError, match=missing.setter):
        missing.get(request_for(app))
    assert len(factory.made) == 1


@pytest.mark.usefixtures("app_env")
def test_both_ports_are_made_by_their_own_factory_and_kept_apart() -> None:
    app = FastAPI()
    provider_factory = RecordingFactory(PROVIDER)
    cipher_factory = RecordingFactory(CIPHER)
    set_spotify_provider_factory(app, provider_factory)
    set_token_cipher_factory(app, cipher_factory)

    provider = get_spotify_provider(request_for(app))
    cipher = get_token_cipher(request_for(app))

    assert isinstance(provider, FakeSpotifyProvider)
    assert isinstance(cipher, FakeTokenCipher)
    assert provider is provider_factory.made[0]
    assert cipher is cipher_factory.made[0]
    assert len(provider_factory.made) == 1
    assert len(cipher_factory.made) == 1


@pytest.mark.parametrize(
    ("kept", "replaced"),
    [(PROVIDER, CIPHER), (CIPHER, PROVIDER)],
    ids=["keeps-provider", "keeps-cipher"],
)
@pytest.mark.usefixtures("app_env")
def test_setting_one_factory_does_not_drop_the_object_of_the_other_port(
    kept: Slot, replaced: Slot
) -> None:
    app = FastAPI()
    kept_factory = RecordingFactory(kept)
    kept.set_factory(app, kept_factory)
    first = kept.get(request_for(app))

    replaced.set_factory(app, RecordingFactory(replaced))

    assert kept.get(request_for(app)) is first
    assert len(kept_factory.made) == 1


# spotify.py가 import해도 되는 모듈의 맨 앞 이름. app의 모듈은 app.core의 것만 된다. 어댑터
# (httpx를 쓰는 app/adapters/spotify.py, cryptography를 쓰는 app/adapters/token_cipher.py)와 기능
# 폴더(app/spotify/)는 create_app()이 넣는다(docs/ARCHITECTURE.md 8절, ADR-029). typing은 두 포트가
# 함께 쓰는 내부 함수의 반환 타입을 적는 데 쓴다.
SPOTIFY_ALLOWED_TOP_MODULES = {"collections", "threading", "typing", "fastapi", "app"}


def test_spotify_module_imports_neither_adapters_nor_feature_folders() -> None:
    imported = imported_modules(SPOTIFY_PATH)

    assert {name.split(".")[0] for name in imported} <= SPOTIFY_ALLOWED_TOP_MODULES
    assert all(name.startswith("app.core.") for name in imported if name.split(".")[0] == "app")
    assert not {"httpx", "cryptography"} & {name.split(".")[0] for name in imported}


def test_core_files_do_not_write_the_spotify_addresses() -> None:
    # Spotify의 주소는 app/adapters/spotify.py에만 적는다(E6 S6.6 못 박을 것). 주석도 센다.
    files = sorted(CORE_DIR.rglob("*.py"))
    assert SPOTIFY_PATH in files  # 전제: 아래 검사가 이 step의 파일을 훑는다.
    found = {
        str(path.relative_to(REPO_ROOT))
        for path in files
        for address in ("accounts.spotify.com", "api.spotify.com")
        if address in path.read_text(encoding="utf-8")
    }
    assert found == set()
