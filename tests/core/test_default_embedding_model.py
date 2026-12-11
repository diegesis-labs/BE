"""DEFAULT_EMBEDDING_MODEL이 비어 있는지 판정하는 함수의 테스트.

TC-6.3.1의 설정 부분이며, 값의 조건은 docs/CONFIGURATION.md 3.4절에 있다.

설정 클래스(app/core/config.py)는 선언만 하므로 판정을 app/core/default_embedding_model.py에 둔다
(docs/DEVELOPMENT.md 4.2절, Epic 6의 1차 리뷰 ARC-3). 설정 클래스가 이 판정을 거치는지는
tests/core/test_config.py가 본다.
"""

import pytest

from app.core.default_embedding_model import check_default_embedding_model


@pytest.mark.parametrize(
    "name",
    [
        "muq-mulan",
        "test-random",
        # 어디에도 등록되지 않은 이름도 받는다. 등록 여부는 여기서 보지 않는다.
        "none-model",
        "a",
        # 앞뒤나 가운데에 공백이 있어도 글자가 있으면 받고, 받은 값을 고치지 않는다. 공백을 걷어 낸
        # 값을 돌려주는 구현을 걸러 낸다.
        " m4 ",
        "m 4",
        "\tm4\n",
    ],
)
def test_name_with_a_character_is_returned_unchanged(name: str) -> None:
    assert check_default_embedding_model(name) == name


@pytest.mark.parametrize("value", ["", " ", "  \t  ", "\n", "　"])
def test_blank_value_raises_value_error_naming_the_setting(value: str) -> None:
    """빈 값과 공백만 있는 값은 거부한다. 길이만 보는 구현은 공백 하나를 받으므로 드러난다.

    설정 클래스의 검증은 ValueError를 검증 오류로 바꾼다. 문장에는 어느 설정값인지가 있어야 하며,
    문구는 판정을 설정 클래스에서 옮기기 전과 글자까지 같다.
    """
    with pytest.raises(ValueError, match="DEFAULT_EMBEDDING_MODEL") as caught:
        check_default_embedding_model(value)

    assert str(caught.value) == "DEFAULT_EMBEDDING_MODEL은 비어 있거나 공백만 있으면 안 된다"
