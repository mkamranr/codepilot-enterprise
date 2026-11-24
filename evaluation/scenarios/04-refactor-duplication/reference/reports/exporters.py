def _cell(value) -> str:
    text = "" if value is None else str(value)
    if any(ch in text for ch in ',"\n'):
        text = '"' + text.replace('"', '""') + '"'
    return text


def _csv(header: str, rows) -> str:
    lines = [header] + [",".join(_cell(v) for v in row) for row in rows]
    return "\r\n".join(lines) + "\r\n"


def export_users(users: list[dict]) -> str:
    return _csv("id,name,email", ((u["id"], u["name"], u["email"]) for u in users))


def export_orders(orders: list[dict]) -> str:
    return _csv("order_id,customer,total", ((o["order_id"], o["customer"], f"{o['total']:.2f}") for o in orders))


def export_products(products: list[dict]) -> str:
    return _csv("sku,title,tags", ((p["sku"], p["title"], ";".join(p.get("tags") or [])) for p in products))
