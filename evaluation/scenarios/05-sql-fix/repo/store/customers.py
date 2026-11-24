import sqlite3


def search_customers(conn: sqlite3.Connection, name: str, limit: int | None = None) -> list[str]:
    sql = f"SELECT name FROM customers WHERE lower(name) LIKE '%{name.lower()}%' ORDER BY name"
    if limit is not None:
        sql += f" LIMIT {limit}"
    return [row[0] for row in conn.execute(sql)]


def customers_in_city(conn: sqlite3.Connection, city: str) -> list[str]:
    return [row[0] for row in conn.execute(f"SELECT name FROM customers WHERE city = '{city}' ORDER BY name")]
