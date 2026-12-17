"""Teste de integração do motor de cruzamento com os dados sintéticos.

Precisa do banco no ar (docker compose up db) e das migrações aplicadas.
Roda com: docker compose exec api pytest
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import engine
from app.main import app

SEED = Path(__file__).resolve().parents[2] / "db" / "seed_sintetico.sql"
if not SEED.exists():  # dentro do container, /app é a pasta api/
    SEED = Path("/seed/seed_sintetico.sql")

ESPERADO = {
    "Q01-L02": "ampliacao_nao_declarada",
    "Q01-L03": "edificacao_nova",
    "Q01-L04": "lote_sem_inscricao",
    "Q01-L06": "area_menor",
}


@pytest.fixture(scope="module")
def client():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("banco indisponível")
    with engine.begin() as c:
        c.connection.driver_connection.execute(SEED.read_text())
    return TestClient(app)


def test_cruzamento_encontra_exatamente_os_erros_plantados(client):
    r = client.post("/cruzamento", json={"levantamento_id": 1})
    assert r.status_code == 200

    with engine.connect() as c:
        achado = dict(c.execute(text("""
            SELECT l.inscricao_lote, d.tipo
            FROM divergencia d JOIN lote l ON l.id = d.lote_id
        """)).all())
    assert achado == ESPERADO


def test_decisao_grava_auditoria_e_nao_decide_duas_vezes(client):
    client.post("/cruzamento", json={"levantamento_id": 1})
    pend = client.get("/divergencias", params={"status": "pendente"}).json()
    alvo = pend[0]
    with engine.connect() as c:
        inicio = c.execute(text("SELECT clock_timestamp()")).scalar_one()

    r = client.post(f"/divergencias/{alvo['id']}/decisao",
                    json={"status": "confirmada", "usuario": "fiscal.teste",
                          "observacao": "conferido na ortofoto"})
    assert r.status_code == 200
    assert r.json()["status"] == "confirmada"

    again = client.post(f"/divergencias/{alvo['id']}/decisao",
                        json={"status": "descartada", "usuario": "fiscal.teste"})
    assert again.status_code == 409

    with engine.connect() as c:
        n = c.execute(text("""
            SELECT count(*) FROM auditoria
            WHERE entidade = 'divergencia' AND entidade_id = :id AND ocorrido_em >= :inicio
        """), {"id": alvo["id"], "inicio": inicio}).scalar_one()
    assert n == 1


def test_auditoria_nao_aceita_alteracao(client):
    with pytest.raises(Exception, match="somente inclusão"):
        with engine.begin() as c:
            c.execute(text("DELETE FROM auditoria"))
