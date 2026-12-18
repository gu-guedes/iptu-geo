"""Segmenta a ortofoto com o SAM 2.1 (modo "segmentar tudo") em blocos de 1024 px.

1. Lê a ortofoto COG já reamostrada para o GSD de trabalho (padrão 8 cm, pelos overviews).
   Em 8 cm uma casa de 10 x 10 m tem 125 px: detalhe suficiente para o SAM e 16 vezes
   menos pixels que os 2 cm originais. A nitidez real da ortofoto de teste é pior que 2 cm.
2. Percorre a imagem em blocos de 1024 px com passo de 768 (256 px = 20 m de sobreposição)
   e pula blocos com menos de 5 % dentro da área útil.
3. Salva as máscaras de cada bloco em blocos/<x>_<y>.npz (bits compactados + confiança).

Roda em CPU (cerca de 4 min por bloco em 4 núcleos) ou GPU, se houver.
Os pesos sam2.1_b.pt são baixados pelo ultralytics na primeira execução.

Uso:
    python segmentar.py --orto ortofoto.tif --aoi area_util.geojson --gsd 0.08 \
        --orto-saida orto8.tif --blocos blocos/
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window
from shapely.geometry import box

from comum import ler_aoi

BLOCO, PASSO = 1024, 768

# Parâmetros do gerador automático de máscaras. A grade de 48 x 48 pontos e os limiares
# mais baixos que o padrão (0,88 / 0,95) acham bem mais telhados cinza colados uns
# nos outros; o pós-processamento descarta o excesso.
PARAMS = dict(points_stride=48, points_batch_size=128, conf_thres=0.80,
              stability_score_thresh=0.90, min_mask_region_area=200)


def reamostrar(orto: Path, gsd: float, saida: Path) -> None:
    with rasterio.open(orto) as src:
        f = gsd / src.res[0]
        w, h = round(src.width / f), round(src.height / f)
        a = src.read([1, 2, 3], out_shape=(3, h, w), resampling=Resampling.average)
        t = src.transform * src.transform.scale(src.width / w, src.height / h)
        prof = dict(driver="GTiff", width=w, height=h, count=3, dtype="uint8",
                    crs=src.crs, transform=t, compress="deflate", tiled=True)
    with rasterio.open(saida, "w", **prof) as d:
        d.write(a)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orto", type=Path, required=True)
    ap.add_argument("--aoi", type=Path, required=True, help="área útil (GeoJSON, GeoPackage...)")
    ap.add_argument("--gsd", type=float, default=0.08)
    ap.add_argument("--orto-saida", type=Path, required=True)
    ap.add_argument("--blocos", type=Path, required=True)
    ap.add_argument("--modelo", default="sam2.1_b.pt")
    args = ap.parse_args()

    from ultralytics import SAM
    from ultralytics.models.sam import predict

    gerar = predict.Predictor.generate
    predict.Predictor.generate = lambda self, im, **_: gerar(self, im, **PARAMS)

    if not args.orto_saida.exists():
        reamostrar(args.orto, args.gsd, args.orto_saida)
    args.blocos.mkdir(parents=True, exist_ok=True)
    modelo = SAM(args.modelo)

    with rasterio.open(args.orto_saida) as src:
        aoi = ler_aoi(args.aoi, src.crs)
        for ty in range(0, src.height - PASSO // 3, PASSO):
            for tx in range(0, src.width - PASSO // 3, PASSO):
                saida = args.blocos / f"{tx}_{ty}.npz"
                win = Window(tx, ty, BLOCO, BLOCO)
                b = box(*rasterio.windows.bounds(win, src.transform))
                if b.intersection(aoi).area / b.area <= 0.05 or saida.exists():
                    continue
                a = src.read(window=win, boundless=True, fill_value=0)
                img = np.ascontiguousarray(np.moveaxis(a, 0, -1)[:, :, ::-1])  # BGR
                t = time.time()
                r = modelo(img, imgsz=BLOCO, verbose=False)[0]
                if r.masks is None:
                    masks, scores = np.zeros((0, BLOCO, BLOCO), bool), np.zeros(0)
                else:
                    masks = r.masks.data.cpu().numpy().astype(bool)
                    scores = r.boxes.conf.cpu().numpy()
                np.savez_compressed(saida, masks=np.packbits(masks, axis=-1),
                                    scores=scores, shape=np.array(masks.shape))
                print(f"bloco {tx},{ty}: {len(masks)} máscaras em {time.time() - t:.0f} s", flush=True)


if __name__ == "__main__":
    main()
