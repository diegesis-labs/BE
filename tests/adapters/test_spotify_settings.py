"""설정에서 Spotify 연결의 두 포트를 만드는 테스트 (TC-6.6.9, ADR-073, ADR-075).

세 값(SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, SPOTIFY_TOKEN_ENCRYPTION_KEY)을 함께 보고 정한다.
하나라도 비어 있거나 암호화 키가 Fernet의 키가 아니면 두 포트가 모두 "설정이 맞지 않을 때의
구현체"이고, 그 구현체는 어느 기능을 부르든 SpotifyNotConfiguredError를 던지며 부를 때마다 문제가 된
설정값의 이름을 로그에 남긴다. 값은 로그에도 예외의 문구에도 남지 않는다.

설정은 app_env 위에 환경변수를 넣어 get_settings()로 만든다. 네트워크에 요청하지 않으며, 소켓을
열거나 이름을 찾는 함수를 막아 두고 그것이 불리지 않았는지도 본다. 앱을 만들어 헬스체크를 부르는
쪽은 tests/test_main.py에 있다.
"""

import inspect
import logging
import re
from collections.abc import Callable

import pytest
from cryptography.fernet import Fernet

from app.adapters.spotify import (
    SpotifyWebProvider,
    UnconfiguredSpotifyProvider,
    UnconfiguredTokenCipher,
    spotify_provider_from_settings,
    spotify_setting_problems,
    token_cipher_from_settings,
)
from app.adapters.token_cipher import FernetTokenCipher
from app.core.config import Settings, get_settings
from app.core.ports import (
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    SpotifyProvider,
    TokenCipher,
    TokenDecryptError,
)
from tests.adapters.test_spotify import (
    CALLBACK_URL,
    refuse_network,
    spotify_env_values,
    use_env,
)
from tests.support.settings import TEST_SPOTIFY_CLIENT_ID, TEST_SPOTIFY_FRONTEND_URL

CLIENT_ID = "SPOTIFY_CLIENT_ID"
CLIENT_SECRET = "SPOTIFY_CLIENT_SECRET"
ENCRYPTION_KEY = "SPOTIFY_TOKEN_ENCRYPTION_KEY"
SETTING_NAMES = (CLIENT_ID, CLIENT_SECRET, ENCRYPTION_KEY)
NOT_A_FERNET_KEY = "not-a-fernet-key"
ADAPTER_LOGGER = "app.adapters.spotify"

# 바꿀 값과 그때 문제가 되는 설정값의 이름. 바꿀 값이 None이면 세 값을 아예 넣지 않는다(app_env가
# 지운다). 나머지 값은 모두 맞는 값이다.
BAD_SETTINGS = [
    pytest.param({CLIENT_ID: ""}, (CLIENT_ID,), id="client-id-empty"),
    pytest.param({CLIENT_SECRET: ""}, (CLIENT_SECRET,), id="client-secret-empty"),
    pytest.param({ENCRYPTION_KEY: ""}, (ENCRYPTION_KEY,), id="encryption-key-empty"),
    pytest.param(None, SETTING_NAMES, id="all-missing"),
    pytest.param({ENCRYPTION_KEY: NOT_A_FERNET_KEY}, (ENCRYPTION_KEY,), id="key-not-fernet"),
]


def bad_settings(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, str] | None
) -> tuple[Settings, dict[str, str]]:
    """그 경우의 설정과, 환경변수에 넣은 Spotify의 값(비어 있지 않은 것만)."""
    if changes is None:
        use_env(monkeypatch, {"FRONTEND_URL": TEST_SPOTIFY_FRONTEND_URL})
        return get_settings(), {}
    values = {**spotify_env_values(), **changes}
    use_env(monkeypatch, values)
    present = {name: value for name, value in values.items() if name in SETTING_NAMES and value}
    return get_settings(), present


def port_calls(
    provider: SpotifyProvider, cipher: TokenCipher
) -> list[tuple[str, Callable[[], object]]]:
    """두 포트의 기능을 모두 부르는 함수들. SpotifyProvider의 다섯과 TokenCipher의 둘이다."""
    return [
        ("ensure_configured", lambda: provider.ensure_configured()),
        ("authorization_url", lambda: provider.authorization_url(state="abc")),
        ("exchange_code", lambda: provider.exchange_code("code-1")),
        ("is_registered", lambda: provider.is_registered("access-1")),
        ("refresh_access_token", lambda: provider.refresh_access_token("refresh-1")),
        ("encrypt", lambda: cipher.encrypt("refresh-1")),
        ("decrypt", lambda: cipher.decrypt("enc(refresh-1)")),
    ]


async def call(function: Callable[[], object]) -> object:
    """함수를 부르고, 코루틴이면 끝까지 기다린다."""
    result = function()
    if inspect.isawaitable(result):
        return await result
    return result


def start_capturing_app_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    # 이 캡처가 어댑터 로거의 기록을 받는지 먼저 확인한다. 받지 못하면 아래의 확인이 비어 버린다.
    logging.getLogger(ADAPTER_LOGGER).debug("canary-adapter-debug")
    assert "canary-adapter-debug" in caplog.text
    caplog.clear()


def setting_names_in(text: str) -> set[str]:
    return set(re.findall(r"SPOTIFY_[A-Z_]+", text))


# --- 포트 --------------------------------------------------------------------------


def test_unconfigured_implementations_satisfy_the_ports() -> None:
    # 타입 검사(pyright)가 두 포트의 모양과 다른 메서드를 잡는다.
    provider: SpotifyProvider = UnconfiguredSpotifyProvider([CLIENT_ID])
    cipher: TokenCipher = UnconfiguredTokenCipher([CLIENT_ID])

    assert isinstance(provider, UnconfiguredSpotifyProvider)
    assert isinstance(cipher, UnconfiguredTokenCipher)


# --- TC-6.6.9 설정이 맞지 않을 때 -------------------------------------------------------------


@pytest.mark.parametrize(("changes", "problems"), BAD_SETTINGS)
async def test_bad_settings_make_both_ports_fail_on_every_call(
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    changes: dict[str, str] | None,
    problems: tuple[str, ...],
) -> None:
    """TC-6.6.9: 만드는 일은 실패하지 않고, 두 포트의 일곱 기능이 모두 같은 예외를 던진다.

    암호화 키만 틀려도 SpotifyProvider가, Client ID만 비어도 TokenCipher가 그 예외를 던진다. 부를
    때마다 문제가 된 이름 하나 이상을 담은 로그 한 줄을 남기며, 문제가 되지 않은 이름과 값은 남기지
    않는다.
    """
    settings, present = bad_settings(monkeypatch, changes)
    attempts = refuse_network(monkeypatch)
    start_capturing_app_logs(caplog)

    assert spotify_setting_problems(settings) == problems
    provider = spotify_provider_from_settings(settings)
    cipher = token_cipher_from_settings(settings)

    assert isinstance(provider, UnconfiguredSpotifyProvider)
    assert isinstance(cipher, UnconfiguredTokenCipher)
    errors: list[BaseException] = []
    for name, function in port_calls(provider, cipher):
        before = len(caplog.records)
        with pytest.raises(
            (SpotifyNotConfiguredError, SpotifyError, SpotifyGrantRevokedError, TokenDecryptError)
        ) as caught:
            await call(function)
        assert type(caught.value) is SpotifyNotConfiguredError, name
        errors.append(caught.value)
        new_records = caplog.records[before:]
        assert len(new_records) == 1, (name, [record.getMessage() for record in new_records])
        assert setting_names_in(new_records[0].getMessage()) == set(problems), name
    assert attempts == []

    assert setting_names_in(caplog.text) == set(problems)
    secrets = [*present.values(), NOT_A_FERNET_KEY, "test-secret"]
    for error in errors:
        assert setting_names_in(str(error)) == set(problems)
    for secret in secrets:
        assert secret not in caplog.text, secret
        for error in errors:
            assert secret not in str(error), secret
            assert secret not in repr(error), secret


@pytest.mark.parametrize(
    "key",
    [
        # 길이는 맞지만 base64url이 아닌 글자가 든 값.
        pytest.param("!" * 44, id="not-base64url"),
        # base64url이지만 16바이트인 값.
        pytest.param("AAAAAAAAAAAAAAAAAAAAAA==", id="sixteen-bytes"),
    ],
)
def test_any_key_fernet_rejects_makes_both_ports_unconfigured(
    app_env: None, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Fernet의 키인지는 Fernet이 그 값을 받는지로 가른다(app/adapters/token_cipher.py)."""
    use_env(monkeypatch, {**spotify_env_values(), ENCRYPTION_KEY: key})
    settings = get_settings()

    assert spotify_setting_problems(settings) == (ENCRYPTION_KEY,)
    assert isinstance(spotify_provider_from_settings(settings), UnconfiguredSpotifyProvider)
    assert isinstance(token_cipher_from_settings(settings), UnconfiguredTokenCipher)


def test_unconfigured_error_names_every_problem_and_logs_on_every_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """같은 구현체를 여러 번 불러도 부를 때마다 로그를 남긴다."""
    start_capturing_app_logs(caplog)
    provider = UnconfiguredSpotifyProvider([CLIENT_SECRET, ENCRYPTION_KEY])

    for _ in range(3):
        with pytest.raises(SpotifyNotConfiguredError) as caught:
            provider.ensure_configured()
        assert setting_names_in(str(caught.value)) == {CLIENT_SECRET, ENCRYPTION_KEY}

    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 3, messages
    assert all(setting_names_in(message) == {CLIENT_SECRET, ENCRYPTION_KEY} for message in messages)


# --- 세 값이 모두 맞을 때 ----------------------------------------------------------------


def test_good_settings_make_the_two_adapters(
    app_env: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """TC-6.6.9: 세 값이 모두 맞으면 SpotifyWebProvider와 FernetTokenCipher가 나온다.

    쓸 수 있는 상태인지 확인하는 기능은 예외 없이 끝나고, 암호화 어댑터는 설정의 키를 쓴다.
    """
    values = spotify_env_values()
    use_env(monkeypatch, values)
    settings = get_settings()
    attempts = refuse_network(monkeypatch)
    start_capturing_app_logs(caplog)

    assert spotify_setting_problems(settings) == ()
    provider = spotify_provider_from_settings(settings)
    cipher = token_cipher_from_settings(settings)

    assert isinstance(provider, SpotifyWebProvider)
    assert isinstance(cipher, FernetTokenCipher)
    provider.ensure_configured()
    url = provider.authorization_url(state="abc")
    assert f"client_id={TEST_SPOTIFY_CLIENT_ID}&" in url
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A5173%2Fapi%2Fspotify%2Fcallback&" in url
    assert CALLBACK_URL == "http://127.0.0.1:5173/api/spotify/callback"
    ciphertext = cipher.encrypt("refresh-1")
    assert Fernet(values[ENCRYPTION_KEY]).decrypt(ciphertext) == b"refresh-1"
    assert attempts == []
    assert caplog.records == []
