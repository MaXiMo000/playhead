"""Engine/session setup.

Defaults to a local SQLite file so the API runs with zero setup while
building the frontend against it. Set DATABASE_URL to a real Postgres DSN
(e.g. postgresql+psycopg2://user:pass@localhost/playhead) for anything past
solo local development -- the schema in models.py is plain SQLAlchemy, no
SQLite-only or Postgres-only types, so the switch is just the env var.
"""
from __future__ import annotations

import os

from sqlalchemy import Table, create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./playhead.db")

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def add_missing_columns(bind: Engine, table: Table) -> None:
    """create_all() makes missing tables but never alters existing ones: add
    the (nullable) columns a newer model declares, so an older database keeps
    working after an upgrade."""
    present = {column["name"] for column in inspect(bind).get_columns(table.name)}
    with bind.begin() as conn:
        for column in table.columns:
            if column.name not in present:
                kind = column.type.compile(dialect=bind.dialect)
                conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {kind}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
