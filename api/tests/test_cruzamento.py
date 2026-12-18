"""Teste de integração do motor de cruzamento com os dados de teste sobre a ortofoto.

Edificações reais (IA sobre a ortofoto), lotes e cadastro sintéticos com erros
plantados conhecidos (db/teste_ortofoto/erros_plantados.csv). O cruzamento tem de
achar exatamente esses erros, nem mais nem menos.

Precisa do banco no ar (docker compose up db) e das migrações aplicadas.
Roda com: docker compose exec api pytest
"""
import csv

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.carga_teste import carregar, pasta_padrao
from app.db import engine
from app.main import app

with open(pasta_padrao() / "erros_plantados.csv", encoding="utf-8") as f:
    ESPERADO = {r["inscricao_lote"]: r["tipo"] for r in csv.DictReader(f)}


@pytest.fixture(scope="module")
def client():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("banco indisponível")
    with engine.begin() as c:
        carregar(c)
    return TestClient(app)


def test_ha_erros_plantados_de_todos_os_tipos():
    assert set(ESPERADO.values()) == {"ampliacao_nao_declarada", "edificacao_nova",
                                      "area_menor", "lote_sem_inscricao"}


def test_cruzamento_encontra_exatamente_os_erros_plantados(client):
    r = client.post("/cruzamento", json={"levantamento_id": 1})
    assert r.status_code == 200

    with engine.connect() as c:
        achado = dict(c.execute(text("""
            SELECT l.inscricao_lote, d.tipo
            FROM divergencia d JOIN lote l ON l.id = d.lote_id
        """)).all())
    faltou = {k: v for k, v in ESPERADO.items() if achado.get(k) != v}
    sobrou = {k: v for k, v in achado.items() if ESPERADO.get(k) != v}
    assert not faltou and not sobrou, f"faltou {faltou}, sobrou {sobrou}"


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
