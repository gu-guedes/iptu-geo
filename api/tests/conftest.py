"""Os testes rodam num banco separado (<nome>_test), para não mexer nos dados de
desenvolvimento que aparecem no mapa. O banco é criado e migrado na primeira execução.
"""
import os

from sqlalchemy.engine import make_url

_url = make_url(os.environ.get("DATABASE_URL", "postgresql+psycopg://iptu:iptu@localhost:5432/iptu"))
TEST_DB = f"{_url.database}_test"
os.environ["DATABASE_URL"] = _url.set(database=TEST_DB).render_as_string(hide_password=False)


def _preparar_banco() -> None:
    import psycopg
    from alembic import command
    from alembic.config import Config

    admin = _url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    try:
        with psycopg.connect(admin, autocommit=True, connect_timeout=3) as c:
            existe = c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone()
            if not existe:
                c.execute(f'CREATE DATABASE "{TEST_DB}"')
    except psycopg.OperationalError:
        return  # sem banco: os testes de integração se pulam sozinhos

    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    command.upgrade(cfg, "head")


_preparar_banco()
