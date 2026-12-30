# Database migrations

Set `DATABASE_URL` to an async SQLAlchemy URL, then run Alembic from the
repository root:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://user:password@localhost:5432/finrag"
uv run --package finrag-api alembic -c services/api/alembic.ini upgrade head
```

For local migration tests, an isolated `sqlite+aiosqlite` URL can be supplied.
Production persistence is PostgreSQL; SQLite does not validate PostgreSQL-only
behavior such as JSONB operations.
