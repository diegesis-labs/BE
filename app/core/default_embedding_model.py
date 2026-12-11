"""DEFAULT_EMBEDDING_MODEL이 비어 있는지 판정한다(docs/CONFIGURATION.md 3.4절).

설정 클래스(app/core/config.py)는 선언만 하고 판정하는 로직을 두지 않는다(docs/DEVELOPMENT.md
4.2절). 그래서 설정 클래스의 검증은 이 모듈의 함수를 부르기만 한다.
"""


def check_default_embedding_model(value: str) -> str:
    """빈 값이거나 공백만 있는 값이면 ValueError를 내고, 아니면 받은 값을 그대로 돌려준다."""
    raise NotImplementedError
