"""SQLite engine + session helpers.

SQLite is local and fast, so we use synchronous SQLModel sessions even inside
async code — DB calls are sub-millisecond. The slow part (talking to printers
over HTTP) is done with async httpx, which keeps the event loop free.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlmodel import Session, SQLModel, create_engine

from . import config

_engine = create_engine(
    config.DB_URL,
    echo=False,
    connect_args={"check_same_thread": False},
)


def init_db() -> None:
    config.ensure_dirs()
    SQLModel.metadata.create_all(_engine)


@contextmanager
def get_session() -> Iterator[Session]:
    with Session(_engine) as session:
        yield session
