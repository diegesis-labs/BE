"""REAL(32비트 실수) 컬럼에서 읽은 값을 되돌리는 변환(app/books/repository.py의 _from_real).

docs/API.md 4.11절이 정한 값을 데이터베이스 없이 확인한다. 평가 라벨은 묶음에 적은 값으로 나오고,
32비트 실수가 담는 자릿수보다 길게 적은 값은 그 32비트 실수가 되는 가장 짧은 십진 표기로 나온다.
라벨은 -1 이상 1 이하이므로(docs/AI_CONTRACT.md 2절) 그 범위의 32비트 실수를 본다.

- 저장소는 asyncpg가 REAL을 64비트로 넓혀 준 값을 받는다. 테스트는 그 값을 struct로 만든다
  (as_float32).
- 가장 짧은 자릿수는 _from_real과 다른 방법으로 구한다(shortest_digits). 32비트 실수의 반올림
  구간을 분수로 정확히 구하고, 그 구간을 조금 넓힌 범위의 십진수를 자릿수가 적은 것부터 모두
  시험한다. _from_real처럼 몇 개의 후보만 시험해 기대값을 구하면, 둘이 같은 후보를 놓쳐도 초록이다.
- 표본은 무작위가 아니라 고정된 규칙으로 고른다(sampled_float32). 실행마다 같은 값을 본다.
"""

import math
import struct
from decimal import Decimal
from fractions import Fraction

import pytest

from app.books.repository import _from_real

# 32비트 실수 1.0의 비트. 0 이상 1 이하의 32비트 실수는 비트가 0부터 이 값까지다.
ONE_BITS = 0x3F800000
# 표본을 고를 때 곱하는 수. 2^32의 황금비에 가까운 홀수라서 곱한 값이 비트의 범위에 고르게 퍼진다.
SPREAD = 2654435761
SAMPLE_COUNT = 10_000


def as_float32(value: float) -> float:
    """REAL 컬럼이 담는 32비트 실수를 64비트로 넓힌 값. asyncpg가 돌려주는 값과 같다."""
    (rounded,) = struct.unpack("f", struct.pack("f", value))
    return rounded


def from_bits(bits: int) -> float:
    (value,) = struct.unpack("<f", struct.pack("<I", bits))
    return value


def to_bits(value: float) -> int:
    (bits,) = struct.unpack("<I", struct.pack("<f", value))
    return bits


def significant_digits(value: float) -> int:
    """value를 가장 짧게 적었을 때의 유효 숫자의 수. 응답의 JSON에 실리는 표기의 자릿수다."""
    return len(Decimal(repr(abs(value))).normalize().as_tuple().digits)


def same_float32(left: float, right: float) -> bool:
    return struct.pack("f", left) == struct.pack("f", right)


def shortest_digits(value: float) -> int:
    """32비트 실수 value(0이 아님)와 같은 32비트 실수가 되는 십진 표기의 가장 적은 유효 숫자의 수.

    이웃한 두 32비트 실수와의 중간점이 반올림 구간의 양 끝이다. 64비트 실수를 거쳐 반올림되는 값도
    빠뜨리지 않게 구간을 양쪽으로 그 폭의 4분의 1씩 넓히고, 그 안의 십진수를 하나씩 시험한다. 한
    자릿수 아래의 단위(10의 q - 1제곱)로도 훑으므로, 구간이 10의 거듭제곱을 넘어가도 놓치지 않는다.
    """
    magnitude = abs(value)
    bits = to_bits(magnitude)
    center = Fraction(magnitude)
    below = Fraction(from_bits(bits - 1)) if bits > 0 else -center
    above = Fraction(from_bits(bits + 1))
    low, high = (below + center) / 2, (center + above) / 2
    slack = (high - low) / 4
    low, high = low - slack, high + slack
    exponent = Decimal(magnitude).adjusted()
    for digits in range(1, 10):
        for q in (exponent - digits, exponent - digits + 1):
            unit = Fraction(10) ** q
            for k in range(max(math.ceil(low / unit), 1), math.floor(high / unit) + 1):
                if len(str(k).rstrip("0")) <= digits and same_float32(float(f"{k}e{q}"), magnitude):
                    return digits
    raise AssertionError(f"9자리 안에 같은 32비트 실수가 되는 표기가 없다: {value!r}")


def sampled_float32() -> list[float]:
    """0보다 크고 1 이하인 32비트 실수의 표본.

    고르게 퍼진 SAMPLE_COUNT개에, 2의 거듭제곱과 10의 거듭제곱 및 그 이웃을 더한다. 2의
    거듭제곱에서는 아래쪽 반올림 구간이 위쪽의 절반이라, 가장 가까운 후보만 시험하면 더 짧은 표기를
    놓친다(2^-96).
    """
    bits = {(n * SPREAD) % (ONE_BITS + 1) for n in range(SAMPLE_COUNT)}
    for exponent_bits in range(1, (ONE_BITS >> 23) + 1):
        power = exponent_bits << 23
        bits.update({power - 1, power, power + 1})
    for exponent in range(-45, 1):
        power = to_bits(as_float32(10.0**exponent))
        bits.update({power - 1, power, power + 1})
    return [from_bits(bit) for bit in sorted(bits) if 0 < bit <= ONE_BITS]


def test_shortest_digits_finds_the_known_shortest_lengths() -> None:
    """기대값을 구하는 도우미가 맞는지 본다. 틀리면 아래 표본 테스트가 틀린 기대에 맞춰진다."""
    assert shortest_digits(as_float32(-0.6)) == 1
    assert shortest_digits(as_float32(0.1234)) == 4
    assert shortest_digits(as_float32(0.123456789)) == 8
    # 2^-96: 가장 가까운 8자리(1.2621774e-29)는 구간 밖이고 반대쪽의 1.2621775e-29가 같은 값이다.
    assert shortest_digits(2.0**-96) == 8
    assert same_float32(1.2621775e-29, 2.0**-96)
    assert not same_float32(1.2621774e-29, 2.0**-96)
    # 32비트 실수로 정확한 값도 찾는다.
    assert shortest_digits(0.25) == 2
    assert shortest_digits(1.0) == 1


# 32비트 실수가 담는 자릿수 안에서 적은 라벨. 유효 숫자 1자리부터 8자리까지다. 반올림해 자릿수를
# 줄이는 구현(소수 셋째 자리, 유효 숫자 6자리나 7자리)은 4자리 이상의 값에서 다른 값을 낸다.
WRITTEN_LABELS = [
    "-0.6",
    "-0.35",
    "0.7",
    "0.1",
    "0.333",
    "-0.999",
    "0.1234",
    "-0.98765",
    "0.123457",
    "0.1234567",
    "0.12345679",
    "0.99999994",
    "-0.00012345",
    "0.25",
    "1",
    "-1",
]


@pytest.mark.parametrize("written", WRITTEN_LABELS)
def test_labels_written_within_the_float32_digits_come_back_as_written(written: str) -> None:
    value = float(written)

    assert _from_real(as_float32(value)) == value


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        (0.123456789, 0.12345679),
        (0.30000001192092896, 0.3),
        (-0.6000000238418579, -0.6),
        # 가장 가까운 8자리 후보가 같은 32비트 실수가 아니어도 반대쪽의 8자리가 같으면 그것이다.
        (2.0**-96, 1.2621775e-29),
        (-(2.0**-96), -1.2621775e-29),
    ],
    ids=["nine-digits", "float32-widened", "negative-widened", "power-of-two", "negative-power"],
)
def test_longer_values_come_back_as_the_shortest_decimal_of_the_same_float32(
    stored: float, expected: float
) -> None:
    assert _from_real(as_float32(stored)) == expected


def test_sampled_float32_come_back_as_the_same_float32_in_the_shortest_decimal() -> None:
    """표본의 32비트 실수마다 같은 32비트 실수로 돌아오고, 그 표기가 가장 짧다. 부호는 그대로다."""
    samples = sampled_float32()
    # 전제: 표본에 2의 거듭제곱인 2^-96이 있고, 수가 충분하다.
    assert 2.0**-96 in samples
    assert len(samples) > SAMPLE_COUNT

    wrong: list[tuple[float, float, int]] = []
    for value in samples:
        shortest = shortest_digits(value)
        for signed in (value, -value):
            result = _from_real(signed)
            assert result is not None
            if (
                not same_float32(result, signed)
                or math.copysign(1.0, result) != math.copysign(1.0, signed)
                or significant_digits(result) != shortest
            ):
                wrong.append((signed, result, shortest))

    assert wrong == []


def test_zero_none_and_the_smallest_subnormal_keep_their_value_and_sign() -> None:
    assert _from_real(None) is None
    positive_zero = _from_real(0.0)
    assert positive_zero == 0.0
    assert positive_zero is not None and math.copysign(1.0, positive_zero) == 1.0
    negative_zero = _from_real(-0.0)
    assert negative_zero == 0.0
    assert negative_zero is not None and math.copysign(1.0, negative_zero) == -1.0
    assert _from_real(2.0**-149) == 1e-45
    assert _from_real(-(2.0**-149)) == -1e-45
