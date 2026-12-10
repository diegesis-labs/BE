"""TokenCipher 포트의 Fernet 구현(ADR-073, ADR-075).

저장할 refresh token을 `cryptography`의 Fernet으로 암호화하고 복호화한다. 암호문은 같은 키를 준
`cryptography`의 `Fernet`이 그대로 복호화하는 Fernet 토큰이다.

- 이 파일은 Fernet만 안다. 서비스의 이름, 설정 클래스, 설정값의 이름을 모르며, 설정이 맞지 않을 때의
  구현체도 여기에 두지 않는다. 암호화는 스트리밍 서비스들이 함께 쓰는 도구이기 때문이다(ADR-075).
- `app/` 안에서 `cryptography`를 import하는 파일은 이것 하나다.
- 복호화에 유효 시간(ttl)을 걸지 않는다. 저장된 refresh token은 연결한 뒤 여섯 달까지 쓰이며,
  만료는 토큰을 발급한 서비스의 응답으로 안다(ADR-073).
- 평문, 암호문, 키를 예외의 문구와 로그에 남기지 않는다. 바깥 라이브러리의 예외는 그 값을 담고
  있을 수 있으므로(UnicodeEncodeError, UnicodeDecodeError의 repr), 아래 도우미가 None으로 바꾸고
  부르는 쪽이 except 블록 밖에서 이 파일의 예외를 던진다. 그래야 원래의 예외가 `__context__`로
  남지 않는다.
- 여러 키를 받는 방식과 키를 바꾸는 기능은 두지 않는다(ADR-073의 재검토 조건).
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.ports import TokenDecryptError


def is_fernet_key(value: str) -> bool:
    """`value`를 `cryptography`의 `Fernet`이 키로 받는지.

    32바이트를 base64url로 적은 값이면 True다. 길이나 정규식으로 직접 가리지 않고 `Fernet`에게
    맡긴다. 어떤 문자열을 받아도 예외를 올리지 않으며, 만든 객체는 버린다.
    """
    return _fernet_or_none(value) is not None


def _fernet_or_none(key: str) -> Fernet | None:
    # 짝이 없는 서로게이트가 든 키에서 `Fernet`은 그 키를 담은 UnicodeEncodeError(ValueError)를
    # 올린다. 그 예외를 밖으로 내지 않는다.
    try:
        return Fernet(key)
    except ValueError:
        return None


def _utf8_or_none(text: str) -> bytes | None:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return None


def _text_or_none(data: bytes) -> str | None:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class FernetTokenCipher:
    """Fernet으로 문자열을 암호화하고 복호화한다. TokenCipher 포트를 구조적으로 만족한다."""

    def __init__(self, key: str) -> None:
        """키가 Fernet의 키가 아니면 ValueError를 던진다. 문구에 키의 값을 넣지 않는다.

        키가 맞는지 먼저 가려 부르는 것은 설정에서 이 어댑터를 만드는 쪽의 일이다. 키는 Fernet
        객체 안에만 두고 따로 담아 두지 않는다.
        """
        fernet = _fernet_or_none(key)
        if fernet is None:
            raise ValueError("Fernet의 키가 아니다")
        self._fernet = fernet

    def encrypt(self, plaintext: str) -> str:
        """평문을 UTF-8로 바꿔 암호화한 Fernet 토큰을 문자열로 돌려준다.

        같은 평문도 암호화할 때마다 암호문이 다르다. UTF-8로 바꿀 수 없는 평문(짝이 없는
        서로게이트)은 ValueError이며, 문구에 평문을 넣지 않는다.
        """
        data = _utf8_or_none(plaintext)
        if data is None:
            raise ValueError("평문을 UTF-8로 바꿀 수 없다")
        return self._fernet.encrypt(data).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        """암호문을 복호화해 UTF-8 문자열로 돌려준다.

        다른 키로 만든 값, 깨진 값, 빈 문자열, 암호문이 아닌 문자열, 복호화한 값이 UTF-8이 아닌
        경우는 모두 TokenDecryptError다. `cryptography`의 예외, ValueError, UnicodeError를 그대로
        올리지 않으며, 문구에 받은 값을 넣지 않는다.
        """
        data = self._decrypt_or_none(ciphertext)
        if data is None:
            raise TokenDecryptError("복호화할 수 없는 값이다")
        plaintext = _text_or_none(data)
        if plaintext is None:
            raise TokenDecryptError("복호화한 값이 UTF-8 문자열이 아니다")
        return plaintext

    def _decrypt_or_none(self, ciphertext: str) -> bytes | None:
        # 받지 않는 길은 둘이다. 깨진 값은 InvalidToken이고, 짝이 없는 서로게이트가 든 값은 그 값을
        # 담은 UnicodeEncodeError(ValueError)다. ttl을 넘기지 않으므로 오래된 암호문도 받는다.
        try:
            return self._fernet.decrypt(ciphertext)
        except InvalidToken, ValueError:
            return None
