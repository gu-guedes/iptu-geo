from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)


def get_conn() -> Iterator[Connection]:
    with engine.begin() as conn:
        yield conn
