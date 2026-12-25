import os

import psycopg
import pytest

from mcp_postgres.database import Database

SETUP = """
drop schema if exists mcp_test cascade;
create schema mcp_test;
create table mcp_test.customers (id int primary key, name text not null, photo bytea);
comment on table mcp_test.customers is 'People who buy things';
create table mcp_test.orders (
    id int primary key,
    customer_id int not null references mcp_test.customers (id),
    total numeric(10, 2) default 0
);
insert into mcp_test.customers values (1, 'Ada', '\\x0102'), (2, repeat('x', 5000), null);
insert into mcp_test.orders select n, 1, n * 1.5 from generate_series(1, 20) n;
create function mcp_test.sneaky() returns int language plpgsql as
    $$ begin delete from mcp_test.orders; return 1; end $$;
"""


@pytest.fixture
def url():
    # The tests recreate the schema "mcp_test" in this database.
    url = os.environ["TEST_DATABASE_URL"]
    with psycopg.connect(url) as conn:
        conn.execute(SETUP)
    yield url
    with psycopg.connect(url) as conn:
        assert conn.execute("select count(*) from mcp_test.orders").fetchone() == (20,)
        conn.execute("drop schema mcp_test cascade")


@pytest.fixture
def database(url):
    return Database(url, max_rows=5, timeout_ms=1000)
