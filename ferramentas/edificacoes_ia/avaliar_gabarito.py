"""Mede o erro das edificações da IA contra um gabarito desenhado à mão.

Gabarito: GeoPackage ou GeoJSON com os polígonos desenhados (por exemplo no QGIS, com
"aderência" desligada, sobre a ortofoto em 2 cm). Se houver uma camada "regiao", ela
delimita a área em que TODAS as edificações foram desenhadas (uma ou duas quadras
inteiras); aí o script também mede falsos positivos e edificações perdidas.

Saídas:
- por edificação do gabarito: área desenhada, área da IA, erro em m² e em %, IoU;
- na região (se houver): área total, precisão e revocação por área, F1.

Uso:
    python avaliar_gabarito.py --gabarito gabarito.gpkg --ia edificacoes_ia.gpkg [--camada-gabarito edificacoes]
"""
from __future__ import annotations

import argparse

import geopandas as gpd
import pyogrio
from shapely.ops import unary_union


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gabarito", required=True)
    ap.add_argument("--camada-gabarito")
    ap.add_argument("--ia", required=True)
    ap.add_argument("--srid", type=int, default=31983)
    a = ap.parse_args()

    gab = gpd.read_file(a.gabarito, layer=a.camada_gabarito).to_crs(epsg=a.srid)
    ia = gpd.read_file(a.ia, layer="edificacoes").to_crs(epsg=a.srid)
    camadas = [c[0] for c in pyogrio.list_layers(a.gabarito)]
    regiao = None
    if "regiao" in camadas:
        regiao = unary_union(gpd.read_file(a.gabarito, layer="regiao").to_crs(epsg=a.srid).geometry)

    print(f"{'edificação':32} {'gabarito':>9} {'IA':>9} {'erro m²':>9} {'erro %':>7} {'IoU':>5}")
    tot_g = tot_i = 0.0
    for i, g in enumerate(gab.itertuples()):
        nome = str(getattr(g, "nome", None) or i + 1)
        viz = ia[ia.intersects(g.geometry)]
        # só conta polígonos da IA que estão majoritariamente sobre esta edificação
        viz = viz[viz.intersection(g.geometry).area >= 0.3 * viz.area]
        u = unary_union(list(viz.geometry)) if len(viz) else None
        ai = u.area if u is not None else 0.0
        inter = u.intersection(g.geometry).area if u is not None else 0.0
        iou = inter / (u.union(g.geometry).area if u is not None else g.geometry.area)
        erro = ai - g.geometry.area
        tot_g += g.geometry.area
        tot_i += ai
        print(f"{nome[:32]:32} {g.geometry.area:9.1f} {ai:9.1f} {erro:+9.1f} "
              f"{100 * erro / g.geometry.area:+6.1f}% {iou:5.2f}")
    print(f"{'TOTAL':32} {tot_g:9.1f} {tot_i:9.1f} {tot_i - tot_g:+9.1f} {100 * (tot_i - tot_g) / tot_g:+6.1f}%")

    if regiao is not None:
        G = unary_union(list(gab.geometry)).intersection(regiao)
        I = unary_union(list(ia.geometry)).intersection(regiao)
        tp = G.intersection(I).area
        prec, rev = tp / I.area, tp / G.area
        print(f"\nRegião {regiao.area:.0f} m²: gabarito {G.area:.1f} m², IA {I.area:.1f} m², "
              f"erro {I.area - G.area:+.1f} m² ({100 * (I.area - G.area) / G.area:+.1f}%)")
        print(f"precisão {prec:.2f}  revocação {rev:.2f}  F1 {2 * prec * rev / (prec + rev):.2f}")


if __name__ == "__main__":
    main()
