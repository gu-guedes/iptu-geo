"""Processa as fotos brutas de um voo no OpenDroneMap (Docker) e separa o que o sistema usa.

Gera, a partir dos JPGs do drone:
- ortofoto (COG), MDS (dsm) e MDT (dtm) em COG, prontos para o TiTiler;
- malha 3D texturizada em OGC 3D Tiles, para a visão 3D do front;
- nuvem de pontos (LAZ), para conferência no QGIS ou CloudCompare.

Uso (de qualquer pasta, com Docker rodando):
    python processar_voo.py --fotos D:/voos/joao_pereira_neto --projeto D:/odm --nome jpn --qualidade normal
    python processar_voo.py ... --gcp D:/voos/joao_pereira_neto/gcp_list.txt   # pontos de controle do Breno
    python processar_voo.py ... --copiar-para ../../data/voos/jpn                # entrega para o TiTiler/API

Depois, a altura das edificações vem do MDS menos o MDT:
    python alturas.py --edificacoes X.gpkg --saida X_3d.gpkg mds --mds <saida>/dsm.tif --mdt <saida>/dtm.tif
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import time
from pathlib import Path

IMAGEM = "opendronemap/odm:3.5.6"

# Perfis de qualidade. "rapido" serve para conferir se as fotos fecham um modelo
# (minutos a poucas horas em notebook); "alta" é para entrega, em máquina com 32 GB+.
PERFIS = {
    "rapido": ["--feature-quality", "low", "--pc-quality", "low", "--mesh-size", "100000",
               "--dem-resolution", "20", "--orthophoto-resolution", "10"],
    "normal": ["--feature-quality", "high", "--pc-quality", "medium", "--mesh-size", "300000",
               "--dem-resolution", "10", "--orthophoto-resolution", "5"],
    "alta": ["--feature-quality", "ultra", "--pc-quality", "high", "--mesh-size", "1000000",
             "--dem-resolution", "5", "--orthophoto-resolution", "2"],
}
EXTENSOES = {".jpg", ".jpeg", ".tif", ".tiff", ".dng"}


def montar_projeto(fotos: Path, projeto: Path, nome: str, gcp: Path | None) -> Path:
    destino = projeto / nome / "images"
    destino.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(fotos.rglob("*")):
        if f.suffix.lower() in EXTENSOES and f.is_file():
            alvo = destino / f.name
            if not alvo.exists():
                shutil.copy2(f, alvo)
            n += 1
    if n < 5:
        raise SystemExit(f"Achei só {n} fotos em {fotos}; o ODM precisa de dezenas, com sobreposição.")
    if gcp:
        shutil.copy2(gcp, projeto / nome / "gcp_list.txt")
    print(f"{n} fotos em {destino}")
    return projeto / nome


def rodar_odm(projeto: Path, nome: str, qualidade: str, gcp: bool, extras: list[str]) -> None:
    cmd = ["docker", "run", "--rm", "-v", f"{projeto.resolve()}:/datasets", IMAGEM,
           "--project-path", "/datasets", nome,
           "--dsm", "--dtm", "--cog", "--3d-tiles", "--skip-report",
           *PERFIS[qualidade], *extras]
    if gcp:
        cmd += ["--gcp", f"/datasets/{nome}/gcp_list.txt"]
    print(" ".join(cmd))
    t = time.time()
    subprocess.run(cmd, check=True)
    print(f"ODM terminou em {(time.time() - t) / 60:.0f} min")


def _corrigir_caixas(no: dict) -> None:
    """O Obj2Tiles (usado pelo ODM 3.5) grava o conteúdo em Z para cima, mas as caixas
    envolventes num eixo trocado: caixa (x, y, z) = conteúdo (x, -altura, norte). Com as
    caixas erradas o deck.gl descarta tiles que estão na tela e escolhe o nível de detalhe
    errado. Reescreve cada caixa no mesmo eixo do conteúdo."""
    b = no.get("boundingVolume", {}).get("box")
    if b:
        cx, cy, cz = b[0:3]
        hx, hy, hz = abs(b[3]), abs(b[7]), abs(b[11])
        no["boundingVolume"]["box"] = [cx, cz, -cy, hx, 0, 0, 0, hz, 0, 0, 0, hy]
    for filho in no.get("children") or []:
        _corrigir_caixas(filho)


def ajustar_tileset(tileset: Path, mdt: Path) -> float:
    """Deixa a malha do ODM pronta para o MapLibre + deck.gl.

    1. Declara o conteúdo como Z para cima (é como o Obj2Tiles grava) e corrige as caixas.
    2. Abaixa a malha para o chão ficar na altura 0: o ODM gera a malha na altitude real
       (ex.: 850 m em Nepomuceno), mas o MapLibre desenha o mapa plano na altura 0, e sem
       isso a malha flutua acima dos lotes. Desloca a origem pela mediana do MDT.
    """
    import json

    import numpy as np
    import rasterio
    from pyproj import Transformer

    with rasterio.open(mdt) as r:
        chao = float(np.ma.median(r.read(1, masked=True)))
    ts = json.loads(tileset.read_text())
    ts["asset"]["gltfUpAxis"] = "Z"
    _corrigir_caixas(ts["root"])
    m = ts["root"]["transform"]
    para_geo = Transformer.from_crs(4978, 4979, always_xy=True)
    para_ecef = Transformer.from_crs(4979, 4978, always_xy=True)
    lon, lat, h = para_geo.transform(*m[12:15])
    m[12:15] = para_ecef.transform(lon, lat, h - chao)
    tileset.write_text(json.dumps(ts, indent=2))
    return chao


def coletar(pasta: Path, saida: Path) -> None:
    """Copia só o que o sistema usa, com nomes fixos."""
    saida.mkdir(parents=True, exist_ok=True)
    mapa = {
        pasta / "odm_orthophoto" / "odm_orthophoto.tif": saida / "ortofoto.tif",
        pasta / "odm_dem" / "dsm.tif": saida / "dsm.tif",
        pasta / "odm_dem" / "dtm.tif": saida / "dtm.tif",
        pasta / "odm_georeferencing" / "odm_georeferenced_model.laz": saida / "nuvem.laz",
    }
    for origem, alvo in mapa.items():
        if origem.exists():
            shutil.copy2(origem, alvo)
            print(f"{alvo}  ({origem.stat().st_size / 1e6:.0f} MB)")
        else:
            print(f"faltou {origem}")
    tiles = pasta / "3d_tiles"
    if tiles.exists():
        shutil.copytree(tiles, saida / "3d_tiles", dirs_exist_ok=True)
        if (saida / "dtm.tif").exists():
            chao = ajustar_tileset(saida / "3d_tiles" / "model" / "tileset.json", saida / "dtm.tif")
            print(f"malha abaixada {chao:.1f} m (mediana do MDT) para encostar no mapa")
        print(f"{saida / '3d_tiles'}  (abrir {saida / '3d_tiles' / 'model' / 'tileset.json'})")
    else:
        print(f"faltou {tiles}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fotos", type=Path, required=True, help="pasta com os JPGs brutos do voo (com EXIF/GPS)")
    ap.add_argument("--projeto", type=Path, required=True, help="pasta de trabalho do ODM (precisa de espaço)")
    ap.add_argument("--nome", default="voo")
    ap.add_argument("--qualidade", choices=PERFIS, default="normal")
    ap.add_argument("--gcp", type=Path, help="gcp_list.txt no formato do ODM")
    ap.add_argument("--copiar-para", type=Path, help="pasta de entrega (ex.: data/voos/<nome>)")
    ap.add_argument("--so-coletar", action="store_true", help="não roda o ODM, só copia as saídas")
    a, extras = ap.parse_known_args()

    pasta = a.projeto / a.nome
    if not a.so_coletar:
        montar_projeto(a.fotos, a.projeto, a.nome, a.gcp)
        rodar_odm(a.projeto, a.nome, a.qualidade, a.gcp is not None, extras)
    coletar(pasta, a.copiar_para or pasta / "entrega")


if __name__ == "__main__":
    main()
