# ADR-003: SQLite for the Decision Log Database

**Status:** Accepted  
**Date:** 2025-01-15  
**Deciders:** Dharmendra Singh Baghel

---

## Context

The agent needs to persist every decision cycle for audit, replay, and circuit breaker lookups. Options evaluated:

| Option | Pros | Cons |
|--------|------|------|
| **SQLite** | Zero setup, file-based, ships with Python | Single-writer, limited concurrent reads |
| PostgreSQL | Production-grade, concurrent, replication | Requires Docker/server, complex setup |
| Redis | Fast, good for counters | Volatile by default, not relational |
| Flat files (JSONL) | Simplest possible | No query support, no indexing, hard to aggregate |

---

## Decision

**SQLite** via SQLAlchemy async ORM (`aiosqlite`).

---

## Rationale

**For a POC, zero infrastructure is a feature.**

The setup script (`setup.sh`) runs `asyncio.run(init_database())` — that's it. No PostgreSQL installation. No Docker. No credentials. The database appears at `./agent_decisions.db`.

**The migration to PostgreSQL is one line:**
```bash
# .env change:
DATABASE_URL=postgresql+asyncpg://user:password@localhost/agent_db
# Code change: none
```

SQLAlchemy's async ORM is database-agnostic. Every query in `DecisionRepository` uses SQLAlchemy's query builder, not raw SQL. The entire codebase has zero database-specific SQL strings.

**SQLite's concurrent write limitation is handled by design:**
All writes go through `DecisionRepository` which creates a new `AsyncSession` per operation. The asyncio event loop serializes these coroutines, ensuring only one write happens at a time. See `LESSONS_LEARNED.md` — this was learned the hard way.

---

## Production Migration

Replace one value in `.env`. Test with the existing test suite (which uses `sqlite+aiosqlite:///:memory:` fixtures). The queries, models, and repository code are identical.

For production scale (thousands of cycles/day), add:
- Connection pooling via SQLAlchemy's `pool_size` and `max_overflow` settings
- An index on `timestamp` for time-range queries (already indexed via `cycle_id`)
- A retention policy: archive cycles older than 90 days to cold storage
