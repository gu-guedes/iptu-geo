import time

from alembic import context
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.config import settings

config = context.config


def wait_for_db(engine, attempts: int = 30, delay: float = 2.0) -> None:
    """Espera o Postgres aceitar conexões (o primeiro boot do PostGIS reinicia o servidor)."""
    for i in range(1, attempts + 1):
        try:
            with engine.connect() as c:
                c.execute(text("SELECT 1"))
            return
        except OperationalError:
            if i == attempts:
                raise
            print(f"banco indisponível, tentativa {i}/{attempts}; aguardando {delay}s", flush=True)
            time.sleep(delay)


def run_migrations_online() -> None:
    engine = create_engine(settings.database_url)
    wait_for_db(engine)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
