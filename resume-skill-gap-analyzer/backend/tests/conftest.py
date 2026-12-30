"""
Tests use a throwaway SQLite file. To run the same tests on Postgres:

    TEST_DATABASE_URL=postgresql://user:password@localhost/test_db pytest tests

Each test app gets its own schema, so that database's other data is not touched.
"""

import os
import uuid

import pytest

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")


@pytest.fixture(scope="session")
def new_database():
    """Call with a monkeypatch and a folder to point the app at an empty database."""
    made = []

    def make(patch, folder):
        patch.setenv("DATA_DIR", str(folder))
        patch.delenv("DATABASE_URL", raising=False)
        if TEST_DATABASE_URL:
            import psycopg
            schema = f"test_{uuid.uuid4().hex}"
            with psycopg.connect(TEST_DATABASE_URL) as conn:
                conn.execute(f"CREATE SCHEMA {schema}")
            made.append(schema)
            joiner = "&" if "?" in TEST_DATABASE_URL else "?"
            patch.setenv("DATABASE_URL", f"{TEST_DATABASE_URL}{joiner}options=-csearch_path%3D{schema}")

    yield make
    if made:
        import psycopg
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            for schema in made:
                conn.execute(f"DROP SCHEMA {schema} CASCADE")
