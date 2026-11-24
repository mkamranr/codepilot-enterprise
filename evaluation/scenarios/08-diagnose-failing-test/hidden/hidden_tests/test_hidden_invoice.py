import pytest

from billing.invoice import invoice_total, line_total


@pytest.mark.parametrize("price,qty,expected", [(0.125, 1, 0.13), (1.005, 1, 1.01), (2.675, 1, 2.68),
                                                (0.1, 3, 0.30)])
def test_line_half_up(price, qty, expected):
    assert line_total(price, qty) == expected


@pytest.mark.parametrize("lines,rate,expected", [([(10.05, 1)], 0.10, 11.06), ([(1.10, 3), (0.20, 1)], 0, 3.50),
                                                 ([(0.15, 3)], 0.10, 0.50), ([(19.99, 2)], 0.075, 42.98),
                                                         ([(1.005, 1)], 0.10, 1.11), ([(1.15, 1)], 0.10, 1.27)])
def test_invoice_half_up(lines, rate, expected):
    assert invoice_total(lines, rate) == expected
