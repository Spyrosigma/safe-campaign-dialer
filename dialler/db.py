"""Connections commit on normal exit and roll back when an exception escapes."""

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


@contextmanager
def database(*, isolated=False):
    url = os.environ["DATABASE_URL"]
    schema = "run_" + uuid4().hex if isolated else "public"
    if isolated:
        with psycopg.connect(url) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with ConnectionPool(
            url,
            min_size=1,
            max_size=32,
            kwargs={
                "row_factory": dict_row,
                "options": f"-c search_path={schema} -c timezone=UTC",
            },
        ) as pool:
            with pool.connection() as conn:
                # API and worker may boot against an empty database together.
                conn.execute("SELECT pg_advisory_xact_lock(840031)")
                conn.execute(Path(__file__).with_name("schema.sql").read_text())
            yield pool
    finally:
        if isolated:
            with psycopg.connect(url) as conn:
                conn.execute(
                    sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
                )


def lock_workspace(conn, workspace_id):
    return conn.execute(
        "SELECT * FROM workspaces WHERE id=%s FOR UPDATE", (workspace_id,)
    ).fetchone()


def balance(row):
    return {
        "cap": row["cap"],
        "active_calls": row["active"],
        "purchased_minutes": row["purchased"],
        "spent_minutes": row["spent"],
        "reserved_minutes": row["active"],
        "available_minutes": row["purchased"] - row["spent"] - row["active"],
    }
