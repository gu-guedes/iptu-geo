"""Importadores: GeoPackage de lotes e edificações e CSV do cadastro."""
import csv

import pyogrio
import pyogrio.raw
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.carga_teste import carregar, pasta_padrao
from app.config import settings
from app.db import engine
from app.importar import ErroImportacao, importar_edificacoes

PASTA = pasta_padrao()


@pytest.fixture(scope="module")
def relatorio():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("banco indisponível")
    with engine.begin() as c:
        return carregar(c)


def test_importa_todos_os_lotes_e_edificacoes(relatorio):
    n_lotes = pyogrio.read_info(PASTA / "lotes_sinteticos.gpkg")["features"]
    n_edif = pyogrio.read_info(PASTA / "edificacoes_ia.gpkg")["features"]
    assert relatorio["lotes"]["gravadas"] == n_lotes
    assert relatorio["edificacoes"]["gravadas"] == n_edif
    with engine.connect() as c:
        srids = c.execute(text("SELECT DISTINCT ST_SRID(geom) FROM edificacao")).scalars().all()
        invalidas = c.execute(text("SELECT count(*) FROM edificacao WHERE NOT ST_IsValid(geom)")).scalar_one()
    assert srids == [settings.srid_local]
    assert invalidas == 0


def test_area_importada_bate_com_o_arquivo(relatorio):
    meta, _, _, campos = pyogrio.raw.read(PASTA / "edificacoes_ia.gpkg", read_geometry=False)
    area_arquivo = campos[list(meta["fields"]).index("area_m2")].sum()
    assert relatorio["edificacoes"]["area_total_m2"] == pytest.approx(area_arquivo, rel=1e-3)


def test_toda_edificacao_fica_ligada_a_um_lote(relatorio):
    e = relatorio["edificacoes"]
    # a tesselação cobre as quadras; só sobram anexos soltos fora delas
    assert e["ligadas_a_lote"] >= 0.97 * e["gravadas"]


def test_cadastro_todo_ligado_a_lote(relatorio):
    with open(PASTA / "cadastro_sintetico.csv", encoding="utf-8") as f:
        n = sum(1 for _ in csv.DictReader(f))
    assert relatorio["cadastro"]["gravadas"] == n
    assert relatorio["cadastro"]["sem_lote"] == []


def test_levantamento_inexistente_e_recusado(relatorio):
    with pytest.raises(ErroImportacao, match="não existe"):
        with engine.begin() as c:
            importar_edificacoes(c, PASTA / "edificacoes_ia.gpkg", levantamento_id=999)


def test_importa_altura_das_edificacoes(relatorio):
    """A altura (m) estimada entra em altura_m sem mexer nos pavimentos do cruzamento."""
    with engine.connect() as c:
        com_altura, pav = c.execute(text(
            "SELECT count(*) FILTER (WHERE altura_m > 0), max(pavimentos) FROM edificacao")).one()
    assert com_altura == relatorio["edificacoes"]["gravadas"]
    assert pav == 1
