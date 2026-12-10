"""TokenCipher 포트의 Fernet 구현(ADR-073, ADR-075). 아직 시그니처만 있다."""


def is_fernet_key(value: str) -> bool:
    raise NotImplementedError


class FernetTokenCipher:
    def __init__(self, key: str) -> None:
        raise NotImplementedError

    def encrypt(self, plaintext: str) -> str:
        raise NotImplementedError

    def decrypt(self, ciphertext: str) -> str:
        raise NotImplementedError
