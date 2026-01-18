# Database Migrations Guide

This guide explains how to manage database migrations for the NBA Win Predictor using Alembic.

## Overview

We use [Alembic](https://alembic.sqlalchemy.org/) for database migrations. Alembic provides:

- **Version Control**: Track schema changes over time
- **Upgrade/Downgrade**: Apply or rollback changes safely
- **Auto-generation**: Detect model changes automatically (optional)

## Quick Start

### Apply All Migrations

```bash
python -m scripts.db.migrate upgrade
```

### Rollback Last Migration

```bash
python -m scripts.db.migrate downgrade
```

### View Current State

```bash
python -m scripts.db.migrate current
```

## Migration Commands

### upgrade

Apply migrations to move the database to a newer version.

```bash
# Apply all pending migrations
python -m scripts.db.migrate upgrade

# Apply up to a specific revision
python -m scripts.db.migrate upgrade 001_initial_schema
```

### downgrade

Rollback migrations to move to an older version.

```bash
# Rollback one migration
python -m scripts.db.migrate downgrade

# Rollback to base (empty database)
python -m scripts.db.migrate downgrade base

# Rollback to a specific revision
python -m scripts.db.migrate downgrade 001_initial_schema
```

### current

Show the current revision(s) of the database.

```bash
python -m scripts.db.migrate current
```

### history

Display migration history.

```bash
# Simple history
python -m scripts.db.migrate history

# Verbose history
python -m scripts.db.migrate history -v
```

### heads

Show current head revision(s).

```bash
python -m scripts.db.migrate heads
```

### generate

Create a new migration script.

```bash
# Manual migration (you write the upgrade/downgrade code)
python -m scripts.db.migrate generate "Add user preferences table"

# Auto-generate from model changes
python -m scripts.db.migrate generate -a "Add user preferences table"
```

### stamp

Mark the database with a specific revision without running migrations.

```bash
# Stamp as up-to-date
python -m scripts.db.migrate stamp head

# Stamp with a specific revision
python -m scripts.db.migrate stamp 001_initial_schema
```

## Creating New Migrations

### Manual Migration

1. Generate a new migration file:

```bash
python -m scripts.db.migrate generate "Add feature X"
```

2. Edit the generated file in `alembic/versions/`:

```python
def upgrade() -> None:
    op.create_table(
        "new_table",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
    )

def downgrade() -> None:
    op.drop_table("new_table")
```

3. Apply the migration:

```bash
python -m scripts.db.migrate upgrade
```

### Auto-generated Migration

1. Update your SQLAlchemy model in `src/db/schema.py`

2. Generate migration with auto-detect:

```bash
python -m scripts.db.migrate generate -a "Add new column to players"
```

3. **Review the generated migration!** Auto-detection isn't perfect.

4. Apply the migration:

```bash
python -m scripts.db.migrate upgrade
```

## Common Operations

### Adding a New Table

```python
def upgrade() -> None:
    op.create_table(
        "odds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.game_id")),
        sa.Column("home_odds", sa.Float()),
        sa.Column("away_odds", sa.Float()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_odds_game_id", "odds", ["game_id"])

def downgrade() -> None:
    op.drop_index("ix_odds_game_id", "odds")
    op.drop_table("odds")
```

### Adding a Column

```python
def upgrade() -> None:
    op.add_column("players", sa.Column("height_inches", sa.Integer()))

def downgrade() -> None:
    op.drop_column("players", "height_inches")
```

### Renaming a Column (SQLite)

SQLite doesn't support `ALTER TABLE RENAME COLUMN` directly. Use batch mode:

```python
def upgrade() -> None:
    with op.batch_alter_table("players") as batch_op:
        batch_op.alter_column("old_name", new_column_name="new_name")

def downgrade() -> None:
    with op.batch_alter_table("players") as batch_op:
        batch_op.alter_column("new_name", new_column_name="old_name")
```

### Adding an Index

```python
def upgrade() -> None:
    op.create_index("ix_games_season_date", "games", ["season", "game_date"])

def downgrade() -> None:
    op.drop_index("ix_games_season_date", "games")
```

## SQLite Considerations

SQLite has limited `ALTER TABLE` support. Use batch mode for complex changes:

```python
def upgrade() -> None:
    # Batch mode recreates the table with changes
    with op.batch_alter_table("players") as batch_op:
        batch_op.add_column(sa.Column("new_col", sa.Integer()))
        batch_op.drop_column("old_col")
```

Our `alembic/env.py` is configured with `render_as_batch=True` for SQLite compatibility.

## Best Practices

### 1. Always Write Downgrade Logic

Every `upgrade()` should have a corresponding `downgrade()`:

```python
def upgrade() -> None:
    op.add_column("players", sa.Column("status", sa.String(50)))

def downgrade() -> None:
    op.drop_column("players", "status")
```

### 2. Test Migrations Locally

Before deploying:

```bash
# Apply
python -m scripts.db.migrate upgrade

# Test your app

# Rollback
python -m scripts.db.migrate downgrade

# Apply again
python -m scripts.db.migrate upgrade
```

### 3. One Logical Change Per Migration

Keep migrations focused:

- **Good**: "Add user preferences table"
- **Bad**: "Add user preferences and update game schema and fix injuries"

### 4. Don't Modify Existing Migrations

Once a migration is deployed or shared, create a new migration for fixes.

### 5. Review Auto-generated Migrations

Auto-detection can miss:
- Data migrations
- Index name changes
- Complex type conversions

Always review generated code!

### 6. Use Descriptive Messages

```bash
# Good
python -m scripts.db.migrate generate "Add home_court_advantage column to predictions"

# Bad
python -m scripts.db.migrate generate "update"
```

## Troubleshooting

### "Target database is not up to date"

The database version doesn't match the expected revision:

```bash
# Check current state
python -m scripts.db.migrate current

# Upgrade to head
python -m scripts.db.migrate upgrade
```

### "Can't locate revision"

Migration file is missing or corrupt:

```bash
# List all revisions
python -m scripts.db.migrate history

# Stamp to a known good state
python -m scripts.db.migrate stamp <revision>
```

### "Table already exists"

Database was created outside of migrations:

```bash
# If database is up-to-date, stamp it
python -m scripts.db.migrate stamp head
```

### SQLite Locked

Close all database connections before running migrations.

## File Structure

```
project/
├── alembic.ini              # Alembic configuration
├── alembic/
│   ├── env.py               # Migration environment config
│   ├── script.py.mako       # Template for new migrations
│   └── versions/
│       └── 001_initial_schema.py  # First migration
└── scripts/
    └── db/
        └── migrate.py       # CLI wrapper
```

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | Database connection URL | `sqlite:///./nba_predictor.db` |
| `ALEMBIC_DATABASE_URL` | Alternate URL for migrations | Falls back to `DATABASE_URL` |

## Running Migrations in Production

1. **Backup your database first!**

2. Apply migrations:
```bash
DATABASE_URL="sqlite:///production.db" python -m scripts.db.migrate upgrade
```

3. Verify:
```bash
DATABASE_URL="sqlite:///production.db" python -m scripts.db.migrate current
```

---

For schema details, see [Schema Design Documentation](../schema/schema_design.md).
