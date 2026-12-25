# mcp-server-postgres

An [MCP](https://modelcontextprotocol.io) server that lets AI tools explore a PostgreSQL database **without being able to change it**.

| Tool | What it does |
|---|---|
| `list_tables` | Readable tables and views, with estimated row counts and comments |
| `describe_table` | Columns, constraints, foreign keys and indexes |
| `query` | Runs one `SELECT`, with row and time limits |

## Setup

Requires Python 3.11 or later.

```bash
git clone https://github.com/cleverpony329-devcom/mcp-server-postgres.git
cd mcp-server-postgres
python3 -m venv .venv && .venv/bin/pip install -e .
```

**1. Create a database role that can only read what you want to share:**

```sql
create role mcp_reader login password 'choose-one';
grant usage on schema public to mcp_reader;
grant select on all tables in schema public to mcp_reader;
```

**2. Add the server to your MCP client.** For clients that use a JSON config:

```json
{
  "mcpServers": {
    "postgres": {
      "command": "/path/to/mcp-server-postgres/.venv/bin/mcp-postgres",
      "env": { "DATABASE_URL": "postgresql://mcp_reader:choose-one@localhost/shop" }
    }
  }
}
```

Keep that file out of version control, because it contains a password.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | required | Connection string |
| `MAX_ROWS` | 200 | Most rows one query returns |
| `QUERY_TIMEOUT_MS` | 10000 | Time limit for each statement |

## How it stays read-only

- **Read-only transaction:** PostgreSQL itself rejects writes, including those hidden inside functions. The transaction is always rolled back.
- **One statement, through a cursor:** `select 1; delete ...` and `commit` are rejected by the database, not by fragile text matching. The cursor also means only the allowed number of rows is fetched.
- **A new connection per call:** locks and settings can't leak into the next call.
- **Quiet errors:** connection failures don't reveal the host, user or password.

The tests try 11 writes and malformed statements against a real database, and check after every test that no data changed.

## What it doesn't protect against

- **Superuser roles.** Read-only transactions don't stop a superuser from calling functions that read server files or end other sessions. Always use a limited role like the one above.
- **Sharing data with the AI.** Query results go to the MCP client and its model. Don't grant access to tables you wouldn't share.
- **Prompt injection.** Text stored in your tables may contain instructions aimed at the model. The server tells the model to treat values as data, but can't enforce it.
- **Load.** The time limit applies per query; nothing limits how often queries run.

## Development

The tests need a PostgreSQL database that they can write to. They create and drop a schema named `mcp_test`.

```bash
.venv/bin/pip install -e ".[dev]"
export TEST_DATABASE_URL=postgresql://postgres:test@localhost:5432/postgres
.venv/bin/ruff check . && .venv/bin/pytest
```

## License

MIT
