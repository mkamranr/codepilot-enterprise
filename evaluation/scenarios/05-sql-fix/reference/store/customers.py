import sqlite3


def _like_pattern(text: str) -> str:
    escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_customers(conn: sqlite3.Connection, name: str, limit: int | None = None) -> list[str]:
    sql = "SELECT name FROM customers WHERE lower(name) LIKE ? ESCAPE '\\' ORDER BY name"
    params: list = [_like_pattern(name)]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    return [row[0] for row in conn.execute(sql, params)]


def customers_in_city(conn: sqlite3.Connection, city: str) -> list[str]:
    return [row[0] for row in conn.execute("SELECT name FROM customers WHERE city = ? ORDER BY name", (city,))]
