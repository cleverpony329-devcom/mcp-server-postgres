import time

import pytest

from mcp_postgres.database import Database, DatabaseError


def test_list_tables(database):
    tables = {t["name"]: t for t in database.list_tables() if t["schema"] == "mcp_test"}
    assert set(tables) == {"customers", "orders"}
    assert tables["customers"]["comment"] == "People who buy things"


def test_describe_table(database):
    result = database.describe_table("orders", "mcp_test")
    assert [c["name"] for c in result["columns"]] == ["id", "customer_id", "total"]
    assert result["columns"][2]["type"] == "numeric(10,2)"
    assert any("REFERENCES mcp_test.customers" in c["definition"] for c in result["constraints"])
    assert len(result["indexes"]) == 1


def test_describe_unknown_table(database):
    with pytest.raises(DatabaseError, match="no readable table"):
        database.describe_table("orders; drop table x", "mcp_test")


def test_query_limits_rows(database):
    result = database.query("select id, total from mcp_test.orders order by id;")
    assert result["columns"] == ["id", "total"]
    assert result["rows"][0] == [1, "1.50"]
    assert len(result["rows"]) == 5 and result["truncated"]
    assert not database.query("select 1 where false")["truncated"]


def test_query_shortens_large_values(database):
    rows = database.query("select name, photo from mcp_test.customers order by id")["rows"]
    assert rows[0] == ["Ada", "<2 bytes>"]
    assert rows[1][0].endswith("(5000 characters)")


# The url fixture checks after every test that no order was deleted.
@pytest.mark.parametrize(
    "sql",
    [
        "delete from mcp_test.orders",
        "with gone as (delete from mcp_test.orders returning *) select * from gone",
        "select 1; delete from mcp_test.orders",
        "select 1; commit; delete from mcp_test.orders",
        "commit",
        "select mcp_test.sneaky()",
        "select set_config('transaction_read_only', 'off', true), mcp_test.sneaky()",
        "drop table mcp_test.orders",
        "copy mcp_test.orders to stdout",
        "not sql",
        "",
    ],
)
def test_writes_and_bad_sql_are_rejected(database, sql):
    with pytest.raises(DatabaseError):
        database.query(sql)


def test_slow_queries_are_cancelled(database):
    start = time.monotonic()
    with pytest.raises(DatabaseError, match="timeout"):
        database.query("select pg_sleep(30)")
    assert time.monotonic() - start < 10


def test_session_locks_do_not_outlive_a_call(database):
    database.query("select pg_advisory_lock(42)::text")
    for _ in range(20):  # the server releases the lock just after the client disconnects
        if database.query("select pg_try_advisory_lock(42)")["rows"] == [[True]]:
            return
        time.sleep(0.1)
    pytest.fail("the lock was not released")


def test_connection_errors_hide_details():
    with pytest.raises(DatabaseError) as error:
        Database("postgresql://someone:hunter2@127.0.0.1:1/db").query("select 1")
    assert str(error.value) == "could not connect to the database"
