"""Carrega os dados de teste sobre a ortofoto real (apaga lotes, cadastro e levantamentos).

- Edificações: polígonos gerados por IA (SAM 2.1) a partir da ortofoto, 1 pavimento
  assumido para todas, porque ainda não há MDS.
- Lotes: SINTÉTICOS, gerados por tesselação em volta das edificações reais.
- Cadastro: SINTÉTICO, com erros plantados conhecidos (erros_plantados.csv).

Uso: python -m app.carga_teste [pasta]   (padrão: /seed/teste_ortofoto ou ../db/teste_ortofoto)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.importar import importar_cadastro, importar_edificacoes, importar_lotes


def pasta_padrao() -> Path:
    local = Path(__file__).resolve().parents[2] / "db" / "teste_ortofoto"
    return local if local.exists() else Path("/seed/teste_ortofoto")


def carregar(conn: Connection, pasta: Path | None = None) -> dict:
    pasta = pasta or pasta_padrao()
    conn.execute(text("TRUNCATE divergencia, edificacao, imovel, lote, levantamento, importacao "
                      "RESTART IDENTITY CASCADE"))
    lev = conn.execute(text("""
        INSERT INTO levantamento (data_voo, descricao, resolucao_cm, ortofoto_cog)
        VALUES ('2026-11-19', 'Ortofoto de teste; edificações por IA (SAM 2.1), 1 pavimento assumido',
                2, '/data/ortofoto.tif')
        RETURNING id
    """)).scalar_one()
    return {
        "levantamento_id": lev,
        "lotes": importar_lotes(conn, pasta / "lotes_sinteticos.gpkg"),
        "edificacoes": importar_edificacoes(conn, pasta / "edificacoes_ia.gpkg", lev),
        "cadastro": importar_cadastro(conn, pasta / "cadastro_sintetico.csv"),
    }


if __name__ == "__main__":
    from app.db import engine

    with engine.begin() as c:
        rel = carregar(c, Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(json.dumps(rel, ensure_ascii=False, indent=2))
