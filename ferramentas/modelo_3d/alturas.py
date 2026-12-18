"""Altura de cada edificação a partir de um raster de altura, por mediana dentro do polígono.

Fontes aceitas:

- ``open-buildings``: Google Open Buildings 2.5D Temporal (2016 a 2023, 4 m efetivos,
  50 cm de pixel, erro médio de ~1,5 m medido só no hemisfério norte). Baixa só a janela
  da área direto do bucket público, sem conta no Earth Engine. Serve para testar a tela 3D;
  não serve para lançar pavimento no IPTU.
- ``mds``: MDS e MDT do voo (saída do OpenDroneMap ou do software do Breno). A altura é
  MDS - MDT (nDSM). É a fonte que vale para pavimentos.

Uso:
    python alturas.py --edificacoes edificacoes.gpkg --saida edificacoes_3d.gpkg open-buildings --ano 2023
    python alturas.py --edificacoes edificacoes.gpkg --saida edificacoes_3d.gpkg mds --mds dsm.tif --mdt dtm.tif

A saída mantém as colunas de entrada e acrescenta ``altura_m``, ``altura_fonte`` e
``pavimentos_estimados`` (altura / pé-direito, arredondado). ``pavimentos`` não é alterado:
quem decide se a estimativa entra no cadastro é o fiscal.
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

import geopandas as gpd
import numpy as np
import pyogrio
import rasterio
from rasterio.features import geometry_mask
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import from_bounds

BUCKET = "https://storage.googleapis.com/open-buildings-temporal-data"
API = "https://storage.googleapis.com/storage/v1/b/open-buildings-temporal-data/o"


def _json(url: str):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def open_buildings_janela(bounds_utm: tuple[float, float, float, float], epsg: int, ano: int,
                          destino: Path) -> Path:
    """Recorta o raster 2.5D (3 bandas: fractional_count, height, presence) da área pedida.

    O bucket se organiza por manifestos ``<s2>_EPSG_<utm>_<ano>_06_30.json``, cada um com
    uma lista de tiles de 12,5 km; procuramos o tile que cobre a área.
    """
    sufixo = f"_EPSG_{epsg}_{ano}_06_30.json"
    nomes = [i["name"] for i in _json(f"{API}?prefix=v1/manifests/&maxResults=5000&fields=items(name)")["items"]
             if i["name"].endswith(sufixo)]
    x0, y0, x1, y1 = bounds_utm
    for nome in nomes:
        m = _json(f"{BUCKET}/{nome}")
        prefixo = m["uriPrefix"].replace("gs://open-buildings-temporal-data", BUCKET)
        for ts in m["tilesets"]:
            for s in ts["sources"]:
                a, d = s["affineTransform"], s["dimensions"]
                tx0, ty1 = a["translateX"], a["translateY"]
                tx1, ty0 = tx0 + d["width"] * a["scaleX"], ty1 + d["height"] * a["scaleY"]
                if tx0 <= x0 and tx1 >= x1 and ty0 <= y0 and ty1 >= y1:
                    url = f"/vsicurl/{prefixo}{s['uris'][0]}"
                    with rasterio.open(url) as r:
                        w = from_bounds(x0, y0, x1, y1, r.transform).round_offsets().round_lengths()
                        dados = r.read(window=w)
                        perfil = r.profile | {"width": dados.shape[2], "height": dados.shape[1],
                                              "transform": r.window_transform(w), "compress": "deflate",
                                              "driver": "GTiff", "tiled": False}
                        perfil.pop("blockxsize", None), perfil.pop("blockysize", None)
                        with rasterio.open(destino, "w", **perfil) as o:
                            o.write(dados)
                            o.descriptions = r.descriptions
                    return destino
    raise SystemExit(f"Open Buildings 2.5D não cobre a área em EPSG:{epsg}, ano {ano}")


def mediana_por_poligono(gdf: gpd.GeoDataFrame, altura: np.ndarray, transform,
                         valido: np.ndarray, minimo_px: int = 4) -> np.ndarray:
    """Mediana dos pixels válidos dentro de cada polígono (NaN se não houver)."""
    saida = np.full(len(gdf), np.nan)
    for i, geom in enumerate(gdf.geometry):
        if geom is None or geom.is_empty:
            continue
        # Encolhe 0,5 m para não pegar a parede/chão da borda do telhado
        interno = geom.buffer(-0.5)
        alvo = interno if not interno.is_empty and interno.area > 4 else geom
        m = ~geometry_mask([alvo], altura.shape, transform, all_touched=False)
        if m.sum() < minimo_px:
            m = ~geometry_mask([geom], altura.shape, transform, all_touched=True)
        v = altura[m & valido]
        if v.size:
            saida[i] = float(np.median(v))
    return saida


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edificacoes", type=Path, required=True)
    ap.add_argument("--saida", type=Path, required=True)
    ap.add_argument("--pe-direito", type=float, default=3.0, help="metros por pavimento (padrão 3,0)")
    ap.add_argument("--altura-padrao", type=float, default=3.5,
                    help="altura usada quando a fonte não tem valor (padrão 3,5 m = 1 pavimento)")
    sub = ap.add_subparsers(dest="fonte", required=True)
    ob = sub.add_parser("open-buildings")
    ob.add_argument("--ano", type=int, default=2023)
    ob.add_argument("--raster", type=Path, default=Path("open_buildings_25d.tif"),
                    help="onde salvar o recorte baixado (reaproveitado se já existir)")
    md = sub.add_parser("mds")
    md.add_argument("--mds", type=Path, required=True, help="modelo digital de superfície (dsm.tif)")
    md.add_argument("--mdt", type=Path, required=True, help="modelo digital de terreno (dtm.tif)")
    a = ap.parse_args()

    camada = pyogrio.list_layers(a.edificacoes)[0][0]
    gdf = gpd.read_file(a.edificacoes, layer=camada)
    if a.fonte == "open-buildings":
        utm = gdf.estimate_utm_crs("WGS 84")
        epsg = utm.to_epsg()
        b = gdf.to_crs(utm).total_bounds
        b = (b[0] - 20, b[1] - 20, b[2] + 20, b[3] + 20)
        if not a.raster.exists():
            open_buildings_janela(b, epsg, a.ano, a.raster)
        with rasterio.open(a.raster) as r:
            altura, presenca, transform, crs = r.read(2), r.read(3), r.transform, r.crs
        valido = (presenca > 0.5) & (altura > 0)
        fonte = f"Google Open Buildings 2.5D {a.ano} (4 m efetivos, estimativa)"
    else:
        with rasterio.open(a.mds) as r:
            mds, transform, crs, nd = r.read(1).astype("float32"), r.transform, r.crs, r.nodata
        # O MDT é lido na grade do MDS: o ODM às vezes desloca a origem em 1 cm, e o
        # software do Breno pode entregar MDT em resolução menor.
        with rasterio.open(a.mdt) as r, WarpedVRT(r, crs=crs, transform=transform, width=mds.shape[1],
                                                 height=mds.shape[0], resampling=Resampling.bilinear) as v:
            mdt = v.read(1).astype("float32")
            if r.nodata is not None:
                mdt[mdt == r.nodata] = np.nan
        altura = mds - mdt
        valido = np.isfinite(altura) & (altura > -1)
        if nd is not None:
            valido &= mds != nd
        fonte = f"nDSM do voo ({a.mds.name} - {a.mdt.name})"

    h = mediana_por_poligono(gdf.to_crs(crs), altura, transform, valido)
    sem = np.isnan(h)
    h = np.where(sem, a.altura_padrao, np.clip(h, 2.5, None)).round(1)
    gdf["altura_m"] = h
    gdf["altura_fonte"] = np.where(sem, "padrão (fonte sem valor)", fonte)
    gdf["pavimentos_estimados"] = np.maximum(1, np.round((h - 0.5) / a.pe_direito)).astype(int)
    if a.saida.resolve() != a.edificacoes.resolve():
        a.saida.unlink(missing_ok=True)
    gdf.to_file(a.saida, driver="GPKG", layer=camada, mode="w")
    q = np.percentile(h[~sem], [10, 50, 90]) if (~sem).any() else [np.nan] * 3
    print(f"{len(gdf)} edificações; {int(sem.sum())} sem valor (altura padrão {a.altura_padrao} m); "
          f"altura p10/p50/p90 = {q[0]:.1f}/{q[1]:.1f}/{q[2]:.1f} m; "
          f"pavimentos estimados: { {int(k): int(v) for k, v in zip(*np.unique(gdf['pavimentos_estimados'], return_counts=True))} }")


if __name__ == "__main__":
    main()
