"""Read-only queries with time and size limits."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import psycopg

MAX_CELL = 2000

_TABLES = """
select n.nspname as schema, c.relname as name,
       case c.relkind when 'v' then 'view' when 'm' then 'materialized view'
                      when 'f' then 'foreign table' else 'table' end as kind,
       case when c.reltuples >= 0 then c.reltuples::bigint end as estimated_rows,
       obj_description(c.oid, 'pg_class') as comment
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where c.relkind in ('r', 'p', 'v', 'm', 'f') and not c.relispartition
  and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname !~ '^pg_t'
  and has_schema_privilege(n.oid, 'usage') and has_table_privilege(c.oid, 'select')
order by 1, 2
"""

_COLUMNS = """
select a.attname as name, format_type(a.atttypid, a.atttypmod) as type,
       not a.attnotnull as nullable, pg_get_expr(d.adbin, d.adrelid) as default,
       col_description(a.attrelid, a.attnum) as comment
from pg_attribute a left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
where a.attrelid = %s and a.attnum > 0 and not a.attisdropped
order by a.attnum
"""

_CONSTRAINTS = """
select conname as name, pg_get_constraintdef(oid) as definition
from pg_constraint where conrelid = %s order by contype, conname
"""

_INDEXES = """
select pg_get_indexdef(indexrelid) as definition
from pg_index where indrelid = %s order by indexrelid
"""


class DatabaseError(Exception):
    """A problem that is safe to show to the MCP client."""


@dataclass(frozen=True)
class Database:
    url: str
    max_rows: int = 200
    timeout_ms: int = 10_000

    @contextmanager
    def _transaction(self) -> Iterator[psycopg.Connection]:
        """A read-only transaction on a new connection, always rolled back.

        A new connection per call means nothing a query does to its session,
        such as taking an advisory lock, can affect the next call.
        """
        try:
            conn = psycopg.connect(self.url, connect_timeout=10, application_name="mcp-postgres")
        except psycopg.Error as exc:
            # The original message can include the host and user name.
            raise DatabaseError("could not connect to the database") from exc
        with conn:
            conn.read_only = True
            try:
                # Running a statement first also stops a query from switching the
                # transaction back to read-write: PostgreSQL only allows that at the start.
                conn.execute(
                    "select set_config('statement_timeout', %s, true)", [str(self.timeout_ms)]
                )
                yield conn
            except psycopg.Error as exc:
                raise DatabaseError(exc.diag.message_primary or str(exc)) from exc
            finally:
                if not conn.closed:
                    conn.rollback()

    def list_tables(self) -> list[dict[str, Any]]:
        with self._transaction() as conn:
            return _dicts(conn.execute(_TABLES))

    def describe_table(self, table: str, schema: str) -> dict[str, Any]:
        with self._transaction() as conn:
            row = conn.execute(
                "select c.oid from pg_class c join pg_namespace n on n.oid = c.relnamespace"
                " where n.nspname = %s and c.relname = %s and c.relkind in ('r','p','v','m','f')"
                " and has_schema_privilege(n.oid, 'usage')"
                " and has_table_privilege(c.oid, 'select')",
                [schema, table],
            ).fetchone()
            if row is None:
                raise DatabaseError(f"no readable table {schema}.{table}")
            return {
                "schema": schema,
                "name": table,
                "columns": _dicts(conn.execute(_COLUMNS, row)),
                "constraints": _dicts(conn.execute(_CONSTRAINTS, row)),
                "indexes": [index for (index,) in conn.execute(_INDEXES, row)],
            }

    def query(self, sql: str) -> dict[str, Any]:
        """Run one SELECT through a cursor, so only max_rows rows are ever fetched."""
        with self._transaction() as conn, conn.cursor(name="mcp") as cursor:
            cursor.execute(sql.strip().removesuffix(";"))
            rows = cursor.fetchmany(self.max_rows + 1)
            return {
                "columns": [column.name for column in cursor.description or []],
                "rows": [[_cell(value) for value in row] for row in rows[: self.max_rows]],
                "truncated": len(rows) > self.max_rows,
            }


def _dicts(cursor: psycopg.Cursor) -> list[dict[str, Any]]:
    names = [column.name for column in cursor.description or []]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def _cell(value: Any) -> Any:
    """Convert a value to something JSON can hold, shortening long text."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    text = str(value)
    return text if len(text) <= MAX_CELL else f"{text[:MAX_CELL]}... ({len(text)} characters)"
