from billing.invoice import invoice_total, line_total


def test_line_total():
    assert line_total(2.50, 4) == 10.00


def test_total_without_tax():
    assert invoice_total([(1.10, 3), (0.20, 1)], 0) == 3.50


def test_total_with_tax():
    # line: 1.005 -> 1.01 (half-up); with 10% tax: 1.111 -> 1.11
    assert invoice_total([(1.005, 1)], 0.10) == 1.11
