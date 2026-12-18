"""Transforma as máscaras do SAM em polígonos de edificação limpos.

Entrada: a pasta de blocos gerada por segmentar.py (um .npz por bloco de 1024 px)
e a ortofoto reamostrada usada na segmentação.
Saída: GeoPackage com a camada "edificacoes" no SRID pedido (padrão 31983).

Etapas:
1. Cada máscara pertence a um único bloco: o do "miolo" que contém o seu centroide
   (os blocos se sobrepõem 256 px; o miolo é o bloco sem 128 px de cada lado).
   Máscaras que encostam na borda de um bloco são descartadas, porque estão cortadas.
2. Classificação por regras: descarta vegetação, piscinas, sombras, chão de terra,
   vias e carros pela cor (HSV e excesso de verde) e pela forma (solidez,
   retangularidade, largura mínima, área).
3. Sobreposição: em ordem de área decrescente, cada máscara aceita "ocupa" os seus
   pixels; a seguinte perde o que já foi ocupado. Assim um telhado inteiro vence
   as partes dele (caixa d'água, platibanda) e nenhum metro quadrado conta duas vezes.
4. Limpeza: abertura e fechamento morfológicos, furos < 4 m² preenchidos,
   simplificação Douglas-Peucker de 0,3 m e, quando o polígono é quase um
   retângulo (retangularidade >= 0,88), troca pelo retângulo mínimo rotacionado.
5. Recorte pela área útil (exclui as bordas distorcidas do mosaico).

Uso:
    python pos_processar.py --blocos blocos/ --orto orto8.tif --aoi area_util.geojson \
        --saida edificacoes_ia.gpkg
"""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import geopandas as gpd
import numpy as np
import rasterio
from rasterio import features
from rasterio.windows import Window
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.ops import unary_union

from comum import ler_aoi

BLOCO = 1024
MARGEM = 128


def carregar_blocos(pasta: Path):
    for f in sorted(pasta.glob("*.npz")):
        tx, ty = (int(v) for v in f.stem.split("_"))
        z = np.load(f)
        n, h, w = z["shape"]
        masks = np.unpackbits(z["masks"], axis=-1, count=w).astype(bool).reshape(n, h, w)
        yield tx, ty, masks, z["scores"]


def atributos(m: np.ndarray, img_hsv: np.ndarray, img_rgb: np.ndarray, gsd: float) -> dict:
    area_px = int(m.sum())
    sel_hsv = img_hsv[m].astype(np.float32)
    sel_rgb = img_rgb[m].astype(np.float32)
    r, g, b = sel_rgb[:, 0], sel_rgb[:, 1], sel_rgb[:, 2]
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    c = max(cs, key=cv2.contourArea)
    hull = cv2.contourArea(cv2.convexHull(c)) or 1
    (_, _), (rw, rh), _ = cv2.minAreaRect(c)
    lado_menor, lado_maior = sorted((rw * gsd, rh * gsd))
    return {
        "area_m2": area_px * gsd * gsd,
        "h": float(np.median(sel_hsv[:, 0])),
        "s": float(np.median(sel_hsv[:, 1])),
        "v": float(np.median(sel_hsv[:, 2])),
        "exg": float(np.mean(2 * g - r - b)),
        "verde_frac": float(np.mean((g > r + 8) & (g > b + 8))),
        "solidez": area_px / hull,
        "retangularidade": area_px / max(rw * rh, 1),
        "lado_menor": lado_menor,
        "lado_maior": lado_maior,
    }


def e_edificacao(a: dict) -> tuple[bool, str]:
    if a["area_m2"] < 6:
        return False, "pequena"
    if a["area_m2"] > 2500:
        return False, "grande_demais"
    if a["verde_frac"] > 0.35 or a["exg"] > 12:
        return False, "vegetacao"
    if 85 <= a["h"] <= 112 and a["s"] > 110 and a["v"] > 110:
        return False, "piscina"
    if a["v"] < 45:
        return False, "sombra"
    if a["lado_menor"] < 2.2:
        return False, "estreita"
    if a["solidez"] < 0.72:
        return False, "forma_irregular"
    if a["retangularidade"] < 0.55:
        return False, "forma_irregular"
    if a["area_m2"] < 15 and a["lado_maior"] < 5.8:
        return False, "carro_ou_objeto"
    # Terra e chão batido: laranja-claro pouco saturado e sem forma de telhado.
    if 6 <= a["h"] <= 24 and 35 < a["s"] < 95 and a["v"] > 135 and a["retangularidade"] < 0.8:
        return False, "terra"
    # Terra vermelha exposta (lote vago): mesma matiz da telha cerâmica, porém menos
    # saturada e mais escura, e em área grande. Telhados cerâmicos daqui têm S > 130.
    if 7 <= a["h"] <= 12 and a["s"] < 128 and a["v"] < 140 and a["area_m2"] > 200:
        return False, "terra"
    # Via ou pátio grande e alongado
    if a["lado_maior"] > 45 and a["lado_menor"] < 14:
        return False, "via"
    return True, "ok"


def limpar(m: np.ndarray, gsd: float) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, k)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
    # preenche furos menores que 4 m²
    inv = (1 - m).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        borda = x == 0 or y == 0 or x + w == m.shape[1] or y + h == m.shape[0]
        if not borda and area * gsd * gsd < 4:
            m[lab == i] = 1
    return m.astype(bool)


def regularizar(p: Polygon, tol: float) -> Polygon:
    p = p.simplify(tol, preserve_topology=True)
    ret = p.minimum_rotated_rectangle
    if ret.area > 0 and p.area / ret.area >= 0.88:
        return ret
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--blocos", type=Path, required=True)
    ap.add_argument("--orto", type=Path, required=True)
    ap.add_argument("--aoi", type=Path, required=True)
    ap.add_argument("--saida", type=Path, required=True)
    ap.add_argument("--srid", type=int, default=31983)
    ap.add_argument("--descartes", type=Path, help="GeoPackage opcional com o que foi descartado e o motivo")
    args = ap.parse_args()

    src = rasterio.open(args.orto)
    gsd = src.res[0]
    aoi = ler_aoi(args.aoi, src.crs)
    W, H = src.width, src.height

    aceitas, descartes = [], []
    for tx, ty, masks, scores in carregar_blocos(args.blocos):
        win = Window(tx, ty, BLOCO, BLOCO)
        rgb = np.moveaxis(src.read(window=win, boundless=True, fill_value=0), 0, -1)
        hsv = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2HSV)
        transf = src.window_transform(win)
        # miolo do bloco, em pixels locais
        x0 = 0 if tx == 0 else MARGEM
        y0 = 0 if ty == 0 else MARGEM
        x1 = BLOCO if tx + BLOCO >= W else BLOCO - MARGEM
        y1 = BLOCO if ty + BLOCO >= H else BLOCO - MARGEM
        cand = []
        for i, m in enumerate(masks):
            if m.sum() == 0:
                continue
            ys, xs = np.nonzero(m)
            cx, cy = xs.mean(), ys.mean()
            if not (x0 <= cx < x1 and y0 <= cy < y1):
                continue
            borda = (xs.min() == 0 and tx > 0) or (ys.min() == 0 and ty > 0) or \
                    (xs.max() == BLOCO - 1 and tx + BLOCO < W) or (ys.max() == BLOCO - 1 and ty + BLOCO < H)
            a = atributos(m, hsv, rgb, gsd)
            ok, motivo = (False, "cortada_no_bloco") if borda else e_edificacao(a)
            if not ok:
                descartes.append((m, transf, motivo, a))
                continue
            cand.append((a["area_m2"], float(scores[i]), m, a))
        ocupado = np.zeros((BLOCO, BLOCO), bool)
        for area, score, m, a in sorted(cand, key=lambda t: -t[0]):
            livre = m & ~ocupado
            if livre.sum() * gsd * gsd < 6 or livre.sum() < 0.5 * m.sum():
                continue
            livre = limpar(livre, gsd)
            ocupado |= livre
            for geom, val in features.shapes(livre.astype(np.uint8), mask=livre, transform=transf):
                p = shape(geom)
                if p.area >= 6:
                    aceitas.append(dict(geometry=regularizar(p, 0.3), confianca=score,
                                        cor_h=a["h"], cor_s=a["s"], cor_v=a["v"]))

    gdf = gpd.GeoDataFrame(aceitas, crs=src.crs)
    # Sobreposição entre blocos: maior primeiro, as outras perdem a interseção.
    gdf = gdf.assign(_a=gdf.area).sort_values("_a", ascending=False).drop(columns="_a")
    finais, uniao = [], None
    for row in gdf.itertuples():
        g = row.geometry if uniao is None else row.geometry.difference(uniao)
        if g.is_empty:
            continue
        partes = [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon) and p.area >= 6]
        if not partes:
            continue
        g = max(partes, key=lambda p: p.area)
        if g.area < 0.5 * row.geometry.area:
            continue
        g = g.intersection(aoi)
        if g.is_empty or g.area < 6:
            continue
        if g.geom_type != "Polygon":
            g = max([p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon)], key=lambda p: p.area)
        finais.append(dict(geometry=g, confianca=round(row.confianca, 3)))
        uniao = g if uniao is None else unary_union([uniao, g])

    out = gpd.GeoDataFrame(finais, crs=src.crs).to_crs(epsg=args.srid)
    out["geometry"] = out.geometry.apply(lambda g: MultiPolygon([g]) if g.geom_type == "Polygon" else g)
    out["area_m2"] = out.area.round(2)
    out["pavimentos"] = 1
    out["pavimentos_fonte"] = "assumido (sem MDS)"
    out["fonte"] = "SAM 2.1 base, ortofoto 8 cm, regras de cor e forma"
    out.insert(0, "id_ia", range(1, len(out) + 1))
    args.saida.unlink(missing_ok=True)
    out.to_file(args.saida, layer="edificacoes", driver="GPKG")
    print(f"{len(out)} edificações, {out.area_m2.sum():.0f} m²")

    if args.descartes:
        rows = []
        for m, transf, motivo, a in descartes:
            for geom, _ in features.shapes(m.astype(np.uint8), mask=m, transform=transf):
                rows.append(dict(geometry=shape(geom), motivo=motivo, area_m2=round(a["area_m2"], 1)))
        d = gpd.GeoDataFrame(rows, crs=src.crs).to_crs(epsg=args.srid)
        args.descartes.unlink(missing_ok=True)
        d.to_file(args.descartes, layer="descartes", driver="GPKG")
        print(d.motivo.value_counts().to_string())


if __name__ == "__main__":
    main()
