import ast
from pathlib import Path

from reports.exporters import export_orders, export_products, export_users

USERS = [{"id": 1, "name": "Ann", "email": "ann@x.io"}, {"id": 2, "name": 'Bob "B", Jr', "email": None}]
ORDERS = [{"order_id": 7, "customer": "ACME, Inc", "total": 12.5}, {"order_id": 8, "customer": "Zed",
                                                                      "total": 3}]
PRODUCTS = [{"sku": "A1", "title": "Line\nbreak", "tags": ["x", "y"]}, {"sku": "B2", "title": "Plain"}]


def test_users_output_unchanged():
    assert export_users(USERS) == 'id,name,email\r\n1,Ann,ann@x.io\r\n2,"Bob ""B"", Jr",\r\n'


def test_orders_output_unchanged():
    assert export_orders(ORDERS) == 'order_id,customer,total\r\n7,"ACME, Inc",12.50\r\n8,Zed,3.00\r\n'


def test_products_output_unchanged():
    assert export_products(PRODUCTS) == 'sku,title,tags\r\nA1,"Line\nbreak",x;y\r\nB2,Plain,\r\n'


def test_quoting_implemented_once():
    source = Path(__file__).resolve().parents[1].joinpath("reports", "exporters.py").read_text("utf-8")
    assert source.count(""".replace('"', '""')""") + source.count(""".replace("\\"", "\\"\\"")""") <= 1
    tree = ast.parse(source)
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert {"export_users", "export_orders", "export_products"} <= names
    assert len(names) >= 4, "expected a shared helper function"
