import sqlite3

ROWS = [("Ann Lee", "Oslo"), ("Sean O'Brien", "Dublin"), ("Bea Obrien", "Cork"), ("Carl Diaz", "Oslo")]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL)")
    conn.executemany("INSERT INTO customers (name, city) VALUES (?, ?)", ROWS)
    return conn
