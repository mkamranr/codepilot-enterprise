def export_users(users: list[dict]) -> str:
    lines = ["id,name,email"]
    for u in users:
        cells = []
        for value in (u["id"], u["name"], u["email"]):
            text = "" if value is None else str(value)
            if any(ch in text for ch in ',"\n'):
                text = '"' + text.replace('"', '""') + '"'
            cells.append(text)
        lines.append(",".join(cells))
    return "\r\n".join(lines) + "\r\n"


def export_orders(orders: list[dict]) -> str:
    lines = ["order_id,customer,total"]
    for o in orders:
        cells = []
        for value in (o["order_id"], o["customer"], f"{o['total']:.2f}"):
            text = "" if value is None else str(value)
            if any(ch in text for ch in ',"\n'):
                text = '"' + text.replace('"', '""') + '"'
            cells.append(text)
        lines.append(",".join(cells))
    return "\r\n".join(lines) + "\r\n"


def export_products(products: list[dict]) -> str:
    lines = ["sku,title,tags"]
    for p in products:
        cells = []
        for value in (p["sku"], p["title"], ";".join(p.get("tags") or [])):
            text = "" if value is None else str(value)
            if any(ch in text for ch in ',"\n'):
                text = '"' + text.replace('"', '""') + '"'
            cells.append(text)
        lines.append(",".join(cells))
    return "\r\n".join(lines) + "\r\n"
