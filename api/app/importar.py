"""Importadores de dados geográficos e do cadastro.

- Lotes (GeoPackage, Shapefile ou qualquer formato vetorial lido pelo GDAL).
- Edificações de um levantamento (idem), com pavimentos e altura (m) opcionais.
- Cadastro imobiliário em CSV.

Cada carga gera uma linha em `importacao` com um relatório (lidas, gravadas, geometrias
corrigidas, área total). Geometrias são reprojetadas para o SRID local, corrigidas com
ST_MakeValid e gravadas como MultiPolygon.

Uso na linha de comando (dentro do container da API):
    python -m app.importar lotes /seed/teste_ortofoto/lotes_sinteticos.gpkg
    python -m app.importar edificacoes /seed/teste_ortofoto/edificacoes_ia.gpkg --levantamento 1
    python -m app.importar cadastro /seed/teste_ortofoto/cadastro_sintetico.csv
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import pyogrio.raw
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.config import settings

SRID = int(settings.srid_local)

# Reprojeta, corrige e garante MultiPolygon. :srid_origem é o CRS do arquivo.
_GEOM = f"""ST_Multi(ST_CollectionExtract(ST_MakeValid(
              ST_Transform(ST_SetSRID(ST_GeomFromWKB(:wkb), :srid_origem), {SRID})), 3))"""


class ErroImportacao(ValueError):
    pass


def _ler_vetor(caminho: Path, camada: str | None):
    meta, _, geoms, campos = pyogrio.raw.read(caminho, layer=camada)
    crs = meta.get("crs") or ""
    if not crs.upper().startswith("EPSG:"):
        raise ErroImportacao(f"{caminho.name}: CRS sem código EPSG ({crs!r}); exporte com EPSG definido")
    nomes = list(meta["fields"])
    linhas = [dict(zip(nomes, valores)) for valores in zip(*campos)] if nomes else [{} for _ in geoms]
    return int(crs.split(":")[1]), geoms, linhas


def _registrar(conn: Connection, tipo: str, arquivo: Path, n: int, relatorio: dict) -> int:
    return conn.execute(text("""
        INSERT INTO importacao (tipo, arquivo, linhas, relatorio)
        VALUES (:tipo, :arquivo, :n, CAST(:rel AS jsonb)) RETURNING id
    """), {"tipo": tipo, "arquivo": arquivo.name, "n": n, "rel": json.dumps(relatorio)}).scalar_one()


def importar_lotes(conn: Connection, caminho: Path, camada: str | None = None,
                   campo_inscricao: str = "inscricao_lote", campo_quadra: str = "quadra") -> dict:
    srid, geoms, linhas = _ler_vetor(caminho, camada)
    if linhas and campo_inscricao not in linhas[0]:
        raise ErroImportacao(f"campo {campo_inscricao!r} não existe em {caminho.name}")
    gravados = sem_geom = 0
    for wkb, attrs in zip(geoms, linhas):
        if wkb is None:
            sem_geom += 1
            continue
        conn.execute(text(f"""
            INSERT INTO lote (inscricao_lote, quadra, geom)
            VALUES (:insc, :quadra, {_GEOM})
        """), {"insc": attrs.get(campo_inscricao), "quadra": attrs.get(campo_quadra),
               "wkb": bytes(wkb), "srid_origem": srid})
        gravados += 1
    rel = {"lidas": len(geoms), "gravadas": gravados, "sem_geometria": sem_geom, "srid_origem": srid}
    rel["importacao_id"] = _registrar(conn, "lotes", caminho, gravados, rel)
    return rel


def importar_edificacoes(conn: Connection, caminho: Path, levantamento_id: int,
                         camada: str | None = None, campo_pavimentos: str = "pavimentos",
                         area_minima_m2: float = 0.0, campo_altura: str = "altura_m") -> dict:
    """Grava as edificações e liga cada uma ao lote com que mais se sobrepõe."""
    srid, geoms, linhas = _ler_vetor(caminho, camada)
    if conn.execute(text("SELECT 1 FROM levantamento WHERE id = :id"),
                    {"id": levantamento_id}).first() is None:
        raise ErroImportacao(f"levantamento {levantamento_id} não existe")
    ids, descartadas = [], 0
    for wkb, attrs in zip(geoms, linhas):
        if wkb is None:
            descartadas += 1
            continue
        pav = attrs.get(campo_pavimentos)
        pav = int(pav) if pav not in (None, "") and int(pav) >= 1 else 1
        alt = attrs.get(campo_altura)
        alt = float(alt) if alt not in (None, "") and float(alt) > 0 else None
        novo = conn.execute(text(f"""
            WITH g AS (SELECT {_GEOM} AS geom)
            INSERT INTO edificacao (levantamento_id, geom, pavimentos, altura_m)
            SELECT :lev, geom, :pav, :alt FROM g
            WHERE NOT ST_IsEmpty(geom) AND ST_Area(geom) >= :amin
            RETURNING id
        """), {"lev": levantamento_id, "pav": pav, "alt": alt, "wkb": bytes(wkb), "srid_origem": srid,
               "amin": area_minima_m2}).scalar_one_or_none()
        if novo is None:
            descartadas += 1
        else:
            ids.append(novo)
    ligadas = conn.execute(text("""
        UPDATE edificacao e SET lote_id = sub.lote_id
        FROM (
            SELECT DISTINCT ON (e.id) e.id, l.id AS lote_id
            FROM edificacao e
            JOIN lote l ON ST_Intersects(e.geom, l.geom)
            WHERE e.id = ANY(:ids)
            ORDER BY e.id, ST_Area(ST_Intersection(e.geom, l.geom)) DESC
        ) sub
        WHERE e.id = sub.id
    """), {"ids": ids}).rowcount
    area = conn.execute(text("SELECT COALESCE(SUM(area_m2), 0) FROM edificacao WHERE id = ANY(:ids)"),
                        {"ids": ids}).scalar_one()
    rel = {"lidas": len(geoms), "gravadas": len(ids), "descartadas": descartadas,
           "ligadas_a_lote": ligadas, "area_total_m2": round(float(area), 1), "srid_origem": srid}
    imp = _registrar(conn, "levantamento", caminho, len(ids), rel)
    conn.execute(text("UPDATE levantamento SET importacao_id = :imp WHERE id = :lev"),
                 {"imp": imp, "lev": levantamento_id})
    rel["importacao_id"] = imp
    return rel


COLUNAS_CADASTRO = ("inscricao", "inscricao_lote", "endereco", "area_terreno_m2",
                    "area_construida_m2", "uso", "padrao")


def importar_cadastro(conn: Connection, caminho: Path) -> dict:
    """CSV com as colunas de COLUNAS_CADASTRO (separador vírgula ou ponto e vírgula)."""
    with open(caminho, newline="", encoding="utf-8-sig") as f:
        amostra = f.read(4096)
        f.seek(0)
        dialeto = csv.Sniffer().sniff(amostra, delimiters=",;")
        linhas = list(csv.DictReader(f, dialect=dialeto))
    faltando = [c for c in COLUNAS_CADASTRO if linhas and c not in linhas[0]]
    if faltando:
        raise ErroImportacao(f"colunas ausentes no CSV: {', '.join(faltando)}")
    sem_lote = []
    for r in linhas:
        lote_id = conn.execute(text("SELECT id FROM lote WHERE inscricao_lote = :i"),
                               {"i": r["inscricao_lote"]}).scalar_one_or_none()
        if lote_id is None:
            sem_lote.append(r["inscricao"])
        conn.execute(text("""
            INSERT INTO imovel (inscricao, lote_id, endereco, area_terreno_m2,
                                area_construida_m2, uso, padrao)
            VALUES (:inscricao, :lote_id, :endereco, :at, :ac, :uso, :padrao)
        """), {"inscricao": r["inscricao"], "lote_id": lote_id, "endereco": r["endereco"],
               "at": float(r["area_terreno_m2"] or 0), "ac": float(r["area_construida_m2"] or 0),
               "uso": r["uso"], "padrao": r["padrao"]})
    rel = {"lidas": len(linhas), "gravadas": len(linhas), "sem_lote": sem_lote}
    rel["importacao_id"] = _registrar(conn, "cadastro", caminho, len(linhas), rel)
    return rel


def main() -> None:
    from app.db import engine

    ap = argparse.ArgumentParser(prog="python -m app.importar")
    sub = ap.add_subparsers(dest="tipo", required=True)
    p = sub.add_parser("lotes")
    p.add_argument("arquivo", type=Path)
    p.add_argument("--camada")
    p.add_argument("--campo-inscricao", default="inscricao_lote")
    p.add_argument("--campo-quadra", default="quadra")
    p = sub.add_parser("edificacoes")
    p.add_argument("arquivo", type=Path)
    p.add_argument("--levantamento", type=int, required=True)
    p.add_argument("--camada")
    p.add_argument("--campo-pavimentos", default="pavimentos")
    p.add_argument("--campo-altura", default="altura_m")
    p = sub.add_parser("cadastro")
    p.add_argument("arquivo", type=Path)
    a = ap.parse_args()

    with engine.begin() as conn:
        if a.tipo == "lotes":
            rel = importar_lotes(conn, a.arquivo, a.camada, a.campo_inscricao, a.campo_quadra)
        elif a.tipo == "edificacoes":
            rel = importar_edificacoes(conn, a.arquivo, a.levantamento, a.camada, a.campo_pavimentos,
                                      campo_altura=a.campo_altura)
        else:
            rel = importar_cadastro(conn, a.arquivo)
    print(json.dumps(rel, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
