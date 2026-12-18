"""Gera lotes e cadastro SINTÉTICOS sobre as edificações reais, com erros plantados.

Não há lotes nem cadastro reais do município ainda. Para testar o cruzamento com
geometria realista:

1. Quadras: fechamento morfológico das edificações (buffer +3,5 m e -3,5 m), furos
   preenchidos e 1 m de folga para a rua. Vãos menores que 7 m viram miolo de quadra;
   as ruas (mais largas) separam as quadras.
2. Lotes: tesselação morfológica. Cada edificação com 20 m² ou mais vira semente; a
   quadra é dividida pelo diagrama de Voronoi de pontos amostrados a cada 1 m no
   contorno das sementes. Cada lote contém a sua edificação inteira; anexos pequenos
   caem no lote vizinho mais próximo.
3. Cadastro: para cada lote calcula a área construída medida exatamente como a função
   fn_cruzar (soma da interseção das edificações >= 12 m² com o lote, x pavimentos) e
   escreve a área do cadastro conforme o cenário sorteado (semente fixa):
     correto                  área medida x U(0,96; 1,04)  -> dentro da tolerância de 10 %
     ampliacao_nao_declarada  área medida x U(0,55; 0,80)
     area_menor               área medida x U(1,25; 1,60)
     edificacao_nova          cadastro como terreno (0 m²)
     lote_sem_inscricao       lote sem imóvel no cadastro
   Os erros só são plantados em lotes com 20 m² ou mais medidos, longe dos limiares.

Saídas na pasta indicada: lotes_sinteticos.gpkg, cadastro_sintetico.csv, erros_plantados.csv.

Uso:
    python gerar_cadastro_sintetico.py --edificacoes edificacoes_ia.gpkg --aoi area_util.geojson --saida ../../db/teste_ortofoto
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely import voronoi_polygons
from shapely.geometry import MultiPoint, MultiPolygon, Polygon
from shapely.ops import unary_union

from comum import ler_aoi

AREA_MINIMA = 12.0      # igual ao padrão de fn_cruzar
CENARIOS = [("correto", 0.80), ("ampliacao_nao_declarada", 0.06), ("area_menor", 0.04),
            ("edificacao_nova", 0.05), ("lote_sem_inscricao", 0.05)]


def sem_furos(g):
    partes = getattr(g, "geoms", [g])
    return unary_union([Polygon(p.exterior) for p in partes if isinstance(p, Polygon)])


def quadras(edif: gpd.GeoDataFrame, aoi) -> list[Polygon]:
    u = unary_union(list(edif.geometry)).buffer(3.5, join_style="mitre").buffer(-3.5, join_style="mitre")
    u = sem_furos(u).buffer(1.0, join_style="mitre").intersection(aoi)
    return sorted([p for p in getattr(u, "geoms", [u]) if p.area > 150],
                  key=lambda p: (-round(p.centroid.y, -1), p.centroid.x))


def tesselar(quadra: Polygon, sementes: gpd.GeoDataFrame) -> list[tuple[int, Polygon]]:
    pts, dono = [], []
    for idx, g in zip(sementes.index, sementes.geometry):
        anel = g.buffer(-0.2).exterior if g.buffer(-0.2).geom_type == "Polygon" else g.exterior
        n = max(int(anel.length / 1.0), 8)
        for d in np.linspace(0, anel.length, n, endpoint=False):
            p = anel.interpolate(d)
            pts.append(p)
            dono.append(idx)
    if len(sementes) == 1:
        return [(sementes.index[0], quadra)]
    cel = voronoi_polygons(MultiPoint(pts), extend_to=quadra.buffer(50), ordered=True)
    por_dono: dict[int, list] = {}
    for c, d in zip(cel.geoms, dono):
        por_dono.setdefault(d, []).append(c)
    out = []
    for d, cs in por_dono.items():
        g = unary_union(cs).intersection(quadra)
        if not g.is_empty:
            partes = [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon)]
            out.append((d, max(partes, key=lambda p: p.area)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edificacoes", required=True)
    ap.add_argument("--aoi", required=True, help="área útil (GeoJSON, GeoPackage...)")
    ap.add_argument("--saida", type=Path, required=True)
    ap.add_argument("--semente", type=int, default=42)
    a = ap.parse_args()

    edif = gpd.read_file(a.edificacoes, layer="edificacoes")
    srid = edif.crs.to_epsg()
    aoi = ler_aoi(a.aoi, srid)
    edif = edif.reset_index(drop=True)

    lotes = []
    for qi, q in enumerate(quadras(edif, aoi), start=1):
        dentro = edif[edif.representative_point().within(q)]
        sementes = dentro[dentro.area >= 20]
        if sementes.empty:
            continue
        cels = sorted(tesselar(q, sementes), key=lambda t: (-round(t[1].centroid.y, 0), t[1].centroid.x))
        for li, (_, g) in enumerate(cels, start=1):
            lotes.append(dict(inscricao_lote=f"Q{qi:02d}-L{li:03d}", quadra=f"Q{qi:02d}",
                              geometry=MultiPolygon([g])))
    lotes = gpd.GeoDataFrame(lotes, crs=srid)

    # Área medida por lote, igual a fn_cruzar
    validas = edif[edif.area >= AREA_MINIMA]
    sidx = validas.sindex
    medida = []
    for g in lotes.geometry:
        cand = validas.iloc[sidx.query(g, predicate="intersects")]
        medida.append(float(sum(c.intersection(g).area * p for c, p in zip(cand.geometry, cand.pavimentos))))
    lotes["area_medida_m2"] = np.round(medida, 2)

    rng = np.random.default_rng(a.semente)
    nomes, pesos = zip(*CENARIOS)
    cadastro, erros = [], []
    for i, l in enumerate(lotes.itertuples()):
        med = l.area_medida_m2
        cen = rng.choice(nomes, p=pesos) if med >= 20 else "correto"
        if cen == "lote_sem_inscricao":
            erros.append((l.inscricao_lote, cen, med, ""))
            continue
        if cen == "correto":
            area = 0.0 if med < AREA_MINIMA else med * rng.uniform(0.96, 1.04)
        elif cen == "ampliacao_nao_declarada":
            area = med * rng.uniform(0.55, 0.80)
        elif cen == "area_menor":
            area = med * rng.uniform(1.25, 1.60)
        else:  # edificacao_nova
            area = 0.0
        area = round(area, 1)
        uso = "terreno" if area == 0 else ("comercial" if med > 250 else "residencial")
        padrao = "alto" if med > 200 else ("medio" if med > 70 else "baixo")
        q, n = l.inscricao_lote[1:3], l.inscricao_lote[-3:]
        cadastro.append(dict(inscricao=f"01.{q}.{n}", inscricao_lote=l.inscricao_lote,
                             endereco=f"Rua Sintética {q}, {int(n) * 10}",
                             area_terreno_m2=round(l.geometry.area, 1), area_construida_m2=area,
                             uso=uso, padrao=padrao))
        if cen != "correto":
            erros.append((l.inscricao_lote, cen, med, area))

    a.saida.mkdir(parents=True, exist_ok=True)
    arq = a.saida / "lotes_sinteticos.gpkg"
    arq.unlink(missing_ok=True)
    lotes.drop(columns="area_medida_m2").to_file(arq, layer="lotes", driver="GPKG")
    with open(a.saida / "cadastro_sintetico.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cadastro[0]))
        w.writeheader()
        w.writerows(cadastro)
    with open(a.saida / "erros_plantados.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["inscricao_lote", "tipo", "area_medida_m2", "area_cadastro_m2"])
        w.writerows(sorted(erros))
    tipos = {t: sum(1 for e in erros if e[1] == t) for t in nomes[1:]}
    print(f"{lotes.quadra.nunique()} quadras, {len(lotes)} lotes, {len(cadastro)} imóveis, "
          f"{len(erros)} erros plantados: {tipos}")


if __name__ == "__main__":
    main()
