"""토큰 암호화 어댑터의 테스트 (TC-6.6.8, ADR-073, ADR-075).

키는 테스트가 그때 `Fernet.generate_key()`로 만든다. 이 레포는 공개이므로 키의 글자를 파일에 적지
않는다. 평문의 예시는 `refresh-1`이다. 네트워크에 요청하지 않는다.

복호화가 실패하는 케이스는 `cryptography`의 `Fernet`이 그 값을 받지 않는다는 것을 전제로 먼저
확인한다. 그래야 "어댑터가 `cryptography`의 예외를 그대로 올리지 않는다"는 단언이 뜻을 가진다.
"""

import base64
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography.fernet import Fernet, InvalidToken

from app.adapters.token_cipher import FernetTokenCipher, is_fernet_key
from app.core.ports import TokenCipher, TokenDecryptError
from tests.adapters.test_google import exception_texts
from tests.support.imports import imported_modules

REPO_ROOT = Path(__file__).resolve().parents[2]
ADAPTER_PATH = REPO_ROOT / "app" / "adapters" / "token_cipher.py"

PLAINTEXT = "refresh-1"
NON_ASCII_PLAINTEXT = "한글 토큰 refresh-1"
ONE_YEAR_SECONDS = 365 * 24 * 60 * 60
# Fernet 토큰은 버전 바이트 0x80과 시각으로 시작하므로, base64url로 적으면 이 글자로 시작한다.
FERNET_TOKEN_PREFIX = "gAAAA"


def new_key() -> str:
    return Fernet.generate_key().decode("ascii")


@pytest.fixture
def key() -> str:
    return new_key()


@pytest.fixture
def cipher(key: str) -> FernetTokenCipher:
    return FernetTokenCipher(key)


def fernet_token(key: str, plaintext: bytes = PLAINTEXT.encode("utf-8")) -> str:
    """어댑터를 거치지 않고 `cryptography`의 `Fernet`으로 바로 만든 암호문."""
    return Fernet(key).encrypt(plaintext).decode("ascii")


def replace_middle(token: str, character: str) -> str:
    """가운데 글자 하나를 `character`로 바꾼다. 가운데는 IV와 암호문의 자리라 바꾸면 값이 깨진다."""
    middle = len(token) // 2
    assert token[middle] != character
    return token[:middle] + character + token[middle + 1 :]


def leaked(error: BaseException, secrets: list[str]) -> list[str]:
    """예외와 그 원인들의 문구에 든 비밀. 빈 문자열은 어느 문구에나 들어 있으므로 세지 않는다."""
    texts = exception_texts(error)
    return [secret for secret in secrets if secret and any(secret in text for text in texts)]


# --- 암호화와 복호화 ---------------------------------------------------------------


def test_encrypting_twice_gives_different_fernet_tokens_that_decrypt_to_the_plaintext(
    key: str, cipher: FernetTokenCipher
) -> None:
    first = cipher.encrypt(PLAINTEXT)
    second = cipher.encrypt(PLAINTEXT)

    assert first != second
    for token in (first, second):
        assert isinstance(token, str)
        assert PLAINTEXT not in token
        assert token.startswith(FERNET_TOKEN_PREFIX)
        assert cipher.decrypt(token) == PLAINTEXT
        # 암호문은 같은 키를 준 `cryptography`의 `Fernet`이 그대로 복호화하는 Fernet 토큰이다.
        assert Fernet(key).decrypt(token.encode("ascii")) == PLAINTEXT.encode("utf-8")


def test_token_encrypted_with_one_key_does_not_decrypt_with_another(
    cipher: FernetTokenCipher,
) -> None:
    token = cipher.encrypt(PLAINTEXT)

    with pytest.raises(InvalidToken):
        Fernet(new_key()).decrypt(token)
    with pytest.raises(TokenDecryptError):
        FernetTokenCipher(new_key()).decrypt(token)


def test_non_ascii_plaintext_is_encrypted_as_utf8_and_round_trips(
    key: str, cipher: FernetTokenCipher
) -> None:
    token = cipher.encrypt(NON_ASCII_PLAINTEXT)

    assert NON_ASCII_PLAINTEXT not in token
    assert cipher.decrypt(token) == NON_ASCII_PLAINTEXT
    assert Fernet(key).decrypt(token) == NON_ASCII_PLAINTEXT.encode("utf-8")


def test_token_made_a_year_ago_still_decrypts(key: str, cipher: FernetTokenCipher) -> None:
    """복호화에는 유효 시간을 걸지 않는다. 만료는 Spotify의 응답으로 안다(ADR-073)."""
    made_at = int(time.time()) - ONE_YEAR_SECONDS
    token = Fernet(key).encrypt_at_time(PLAINTEXT.encode("utf-8"), made_at).decode("ascii")
    # 전제: 유효 시간을 걸면 거부되는 오래된 암호문이다.
    with pytest.raises(InvalidToken):
        Fernet(key).decrypt(token, ttl=24 * 60 * 60)

    assert cipher.decrypt(token) == PLAINTEXT


def test_plaintext_that_cannot_be_utf8_is_refused_without_the_plaintext(
    cipher: FernetTokenCipher,
) -> None:
    """UTF-8로 바꿀 수 없는 평문(짝이 없는 서로게이트)은 ValueError이고, 문구에 평문이 없다.

    `str.encode`의 UnicodeEncodeError는 repr에 평문 전체를 담는다.
    """
    with pytest.raises(ValueError) as caught:
        cipher.encrypt(PLAINTEXT + "\ud800")

    assert not isinstance(caught.value, UnicodeError)
    assert leaked(caught.value, [PLAINTEXT]) == []


# --- 복호화의 실패 -------------------------------------------------------------------


def from_another_key(key: str) -> tuple[str, list[str]]:
    other_key = new_key()
    return fernet_token(other_key), [other_key]


def with_one_character_changed(key: str) -> tuple[str, list[str]]:
    token = fernet_token(key)
    middle_character = token[len(token) // 2]
    return replace_middle(token, "A" if middle_character != "A" else "B"), []


def empty_string(key: str) -> tuple[str, list[str]]:
    return "", []


def plaintext_as_is(key: str) -> tuple[str, list[str]]:
    return PLAINTEXT, []


def with_a_non_ascii_character(key: str) -> tuple[str, list[str]]:
    return replace_middle(fernet_token(key), "가"), []


def with_a_lone_surrogate(key: str) -> tuple[str, list[str]]:
    """짝이 없는 서로게이트가 든 값. `Fernet`은 이 값을 담은 UnicodeEncodeError를 올린다.

    그 예외의 repr은 서로게이트를 이스케이프해 적으므로, 앞뒤의 글자로 새는지를 본다.
    """
    token = fernet_token(key)
    middle = len(token) // 2
    return replace_middle(token, "\ud800"), [token[:middle], token[middle + 1 :]]


BrokenCase = Callable[[str], tuple[str, list[str]]]

BROKEN_CIPHERTEXTS: dict[str, BrokenCase] = {
    "다른 키로 만든 암호문": from_another_key,
    "글자 하나를 바꾼 암호문": with_one_character_changed,
    "빈 문자열": empty_string,
    "평문 그대로": plaintext_as_is,
    "ASCII가 아닌 글자가 든 값": with_a_non_ascii_character,
    "짝이 없는 서로게이트가 든 값": with_a_lone_surrogate,
}


@pytest.mark.parametrize("case", BROKEN_CIPHERTEXTS)
def test_broken_ciphertext_raises_only_token_decrypt_error_without_secrets(
    case: str, key: str, cipher: FernetTokenCipher
) -> None:
    ciphertext, extra_secrets = BROKEN_CIPHERTEXTS[case](key)
    # 전제: `cryptography`의 `Fernet`도 이 값을 받지 않는다. 받지 않는 길은 InvalidToken과
    # ValueError(UnicodeEncodeError) 두 가지다.
    with pytest.raises((InvalidToken, ValueError)):
        Fernet(key).decrypt(ciphertext)

    with pytest.raises(TokenDecryptError) as caught:
        cipher.decrypt(ciphertext)

    error = caught.value
    assert type(error) is TokenDecryptError
    assert not isinstance(error, InvalidToken | ValueError)
    assert leaked(error, [PLAINTEXT, ciphertext, key, *extra_secrets]) == []


def test_plaintext_that_is_not_utf8_raises_token_decrypt_error_without_the_plaintext(
    key: str, cipher: FernetTokenCipher
) -> None:
    """같은 키로 만들었지만 평문이 UTF-8이 아닌 값.

    `bytes.decode`의 UnicodeDecodeError는 repr에 평문의 바이트를 모두 담는다.
    """
    ciphertext = fernet_token(key, b"\xff" + PLAINTEXT.encode("utf-8"))
    # 전제: `Fernet`은 이 값을 복호화한다. 실패하는 곳은 UTF-8로 바꾸는 단계다.
    assert Fernet(key).decrypt(ciphertext) == b"\xff" + PLAINTEXT.encode("utf-8")

    with pytest.raises(TokenDecryptError) as caught:
        cipher.decrypt(ciphertext)

    assert type(caught.value) is TokenDecryptError
    assert leaked(caught.value, [PLAINTEXT, ciphertext, key]) == []


# --- 키 ----------------------------------------------------------------------------

NOT_FERNET_KEYS = {
    "빈 문자열": "",
    "not-a-fernet-key": "not-a-fernet-key",
    "16바이트를 base64url로 적은 값": base64.urlsafe_b64encode(bytes(range(16))).decode("ascii"),
    "base64url이 아닌 44자": "!" * 44,
    "ASCII가 아닌 44자": "가" * 44,
    "짝이 없는 서로게이트 44자": "\ud800" * 44,
    "표준 base64로 적은 32바이트": base64.b64encode(bytes([0xFB] * 32)).decode("ascii"),
}


def test_generated_key_is_a_fernet_key(key: str) -> None:
    assert is_fernet_key(key) is True


@pytest.mark.parametrize("value", NOT_FERNET_KEYS.values(), ids=list(NOT_FERNET_KEYS))
def test_value_that_fernet_refuses_is_not_a_fernet_key(value: str) -> None:
    # 전제: `cryptography`의 `Fernet`이 이 값을 키로 받지 않는다.
    with pytest.raises(ValueError):
        Fernet(value)

    assert is_fernet_key(value) is False


def test_key_with_a_non_ascii_character_is_not_a_fernet_key(key: str) -> None:
    value = replace_middle(key, "가")
    with pytest.raises(ValueError):
        Fernet(value)

    assert is_fernet_key(value) is False


@pytest.mark.parametrize(
    "value",
    [value for value in NOT_FERNET_KEYS.values() if value],
    ids=[name for name, value in NOT_FERNET_KEYS.items() if value],
)
def test_cipher_refuses_a_key_that_is_not_a_fernet_key_without_the_key(value: str) -> None:
    with pytest.raises(ValueError) as caught:
        FernetTokenCipher(value)

    # 짝이 없는 서로게이트는 repr에 이스케이프한 글자로 적히므로 그 꼴도 본다.
    assert leaked(caught.value, [value, repr(value)[1:-1]]) == []


# --- 구조 ----------------------------------------------------------------------------


def test_adapter_satisfies_token_cipher_port(key: str) -> None:
    port: TokenCipher = FernetTokenCipher(key)

    assert port.decrypt(port.encrypt(PLAINTEXT)) == PLAINTEXT


def test_adapter_imports_only_cryptography_ports_and_standard_library() -> None:
    """이 파일은 Fernet만 안다. 설정 클래스와 서비스를 모른다(ADR-075)."""
    modules = imported_modules(ADAPTER_PATH)
    packages = {name.split(".")[0] for name in modules}
    app_modules = {name for name in modules if name.split(".")[0] == "app"}

    assert packages - set(sys.stdlib_module_names) == {"app", "cryptography"}
    assert {name for name in app_modules if not name.startswith("app.core.ports.")} == {
        "app.core.ports"
    }
    # 평문, 암호문, 키를 로그에 남기지 않는다. 로그를 남길 일이 없으므로 logging을 쓰지 않는다.
    assert "logging" not in packages


def test_adapter_names_no_service_setting_or_multiple_keys() -> None:
    source = ADAPTER_PATH.read_text(encoding="utf-8")
    # 전제: 읽은 것이 어댑터의 내용이다.
    assert "class FernetTokenCipher" in source

    assert "spotify" not in source.casefold()
    assert "ENCRYPTION_KEY" not in source
    assert "MultiFernet" not in source
