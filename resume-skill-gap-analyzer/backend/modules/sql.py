"""
One way to talk to two databases.

Set DATABASE_URL to use Postgres (Railway sets it when you link a Postgres
service). Without it, everything is kept in a SQLite file, so running the app on
a laptop needs no setup. Queries are written once, with `?` for values.
"""

import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterable

from loguru import logger

STARTUP_WAIT_SECONDS = 60
CHECK_AFTER_IDLE_SECONDS = 30


def _clean(value: Any) -> Any:
    # Some PDFs contain null characters, which Postgres refuses to store.
    return value.replace("\x00", "") if isinstance(value, str) else value


class SqliteConnection:
    is_postgres = False

    def __init__(self, raw) -> None:
        self._raw = raw

    def execute(self, sql: str, values: Iterable = ()):
        return self._raw.execute(sql, tuple(values))

    def insert(self, sql: str, values: Iterable) -> int:
        """Run an INSERT and return the new row's id."""
        return self._raw.execute(f"{sql} RETURNING id", tuple(values)).fetchall()[0]["id"]

    def insert_many(self, sql: str, rows: Iterable[Iterable]) -> None:
        self._raw.executemany(sql, rows)

    def script(self, sql: str) -> None:
        self._raw.executescript(sql)

    def add_column(self, table: str, column: str, definition: str) -> None:
        """Add a column to a table made by an older version of the app."""
        existing = {c["name"] for c in self.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in existing:
            self.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def lock(self, table: str, row_id) -> None:
        """Until this transaction ends, let no one else change what belongs to this row."""
        self._raw.execute("BEGIN IMMEDIATE")


class PostgresConnection:
    is_postgres = True

    def __init__(self, raw) -> None:
        self._raw = raw

    @staticmethod
    def _translate(sql: str) -> str:
        return sql.replace("%", "%%").replace("?", "%s")

    def execute(self, sql: str, values: Iterable = ()):
        return self._raw.execute(self._translate(sql), [_clean(v) for v in values])

    def insert_many(self, sql: str, rows: Iterable[Iterable]) -> None:
        with self._raw.cursor() as cursor:
            cursor.executemany(self._translate(sql), [[_clean(v) for v in row] for row in rows])

    def insert(self, sql: str, values: Iterable) -> int:
        return self.execute(f"{sql} RETURNING id", values).fetchone()["id"]

    def script(self, sql: str) -> None:
        self._raw.execute(sql.replace(
            "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"))

    def add_column(self, table: str, column: str, definition: str) -> None:
        self.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")

    def lock(self, table: str, row_id) -> None:
        self.execute(f"SELECT 1 FROM {table} WHERE id = ? FOR UPDATE", (row_id,))


class Sqlite:
    def __init__(self, path: str) -> None:
        self.path = path
        with sqlite3.connect(path) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.close()

    @contextmanager
    def connect(self):
        raw = sqlite3.connect(self.path)
        raw.row_factory = lambda cursor, row: dict(zip((c[0] for c in cursor.description), row))
        raw.execute("PRAGMA foreign_keys=ON")
        raw.execute("PRAGMA synchronous=NORMAL")
        raw.execute("PRAGMA secure_delete=ON")  # deleted resumes are overwritten, not just unlisted
        try:
            yield SqliteConnection(raw)
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()

    single = connect

    def close(self) -> None:
        pass


class Postgres:
    def __init__(self, url: str) -> None:
        import psycopg
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        if not url.startswith(("postgres://", "postgresql://")):
            raise RuntimeError("DATABASE_URL must start with postgresql:// (or be left empty to use SQLite).")

        # On a fresh deploy the database can take a few seconds to answer.
        deadline = time.monotonic() + STARTUP_WAIT_SECONDS
        while True:
            try:
                psycopg.connect(url, connect_timeout=5).close()
                break
            except psycopg.OperationalError as e:
                if time.monotonic() > deadline:
                    # Stop here. Quietly using a temporary file would lose people's data.
                    raise RuntimeError(f"Could not connect to Postgres: {e}") from None
                logger.warning("[Database] Postgres is not answering yet, trying again")
                time.sleep(2)

        def check(raw) -> None:
            # Replace connections that died while idle, such as after a database restart.
            # Checking is a trip to the database, so skip it for one that was just used.
            if time.monotonic() - getattr(raw, "last_used", 0) > CHECK_AFTER_IDLE_SECONDS:
                ConnectionPool.check_connection(raw)

        self._pool = ConnectionPool(
            url, min_size=1, max_size=10, timeout=15, open=True, check=check,
            kwargs={"row_factory": dict_row, "connect_timeout": 5, "autocommit": True},
        )

    @contextmanager
    def connect(self):
        """A transaction: everything inside is saved together, or not at all."""
        with self.single() as conn, conn._raw.transaction():
            yield conn

    @contextmanager
    def single(self):
        """For one statement. Saves the two extra trips that start and end a transaction."""
        with self._pool.connection() as raw:
            yield PostgresConnection(raw)
            raw.last_used = time.monotonic()

    def close(self) -> None:
        self._pool.close()
