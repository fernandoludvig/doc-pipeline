from decimal import Decimal as D

import pytest

from docpipe.schema import to_decimal


@pytest.mark.parametrize("raw,expected", [
    ("21.839,00", D("21839.00")),   # pt-BR
    ("1.234.567,8", D("1234567.8")),
    ("509,07", D("509.07")),
    ("1,234.56", D("1234.56")),     # en-US
    ("1,234,567", D("1234567")),
    ("1234.56", D("1234.56")),
    ("R$ 1.039,95", D("1039.95")),
    ("$ 12.50", D("12.50")),
    ("-3,00", D("-3.00")),
    (12, D("12")),
    ("0", D("0")),
])
def test_money_formats(raw, expected):
    assert to_decimal(raw) == expected


@pytest.mark.parametrize("raw", ["about 30", "", "1.2.3,4,5", "NaN", "Infinity", "12,34,5", None, True, "1e5"])
def test_unparseable_is_none(raw):
    assert to_decimal(raw) is None
