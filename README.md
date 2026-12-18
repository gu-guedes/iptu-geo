# IPTU Geo

Sistema para verificar e atualizar o IPTU de prefeituras: cruza o cadastro imobiliário com o aerolevantamento, lista as divergências, o fiscal confirma no mapa e o sistema exporta a atualização para o sistema tributário.

## Stack

| Camada | Ferramenta | Porta |
| --- | --- | --- |
| Banco geográfico | PostgreSQL 16 + PostGIS 3.4 | 5432 |
| API | Python 3.12 + FastAPI + SQLAlchemy Core + Alembic | 8000 |
| Tiles vetoriais (lotes, edificações, divergências) | Martin | 3000 |
| Tiles raster (ortofoto COG) | TiTiler | 8080 |
| Front | React + TypeScript + MapLibre GL (Vite) | 5173 |

Geometrias ficam em SIRGAS 2000 / UTM (`SRID_LOCAL`, padrão 31983 = fuso 23S), em metros, e uma coluna gerada `geom_wgs` (EPSG:4326) alimenta o mapa.

## Subir o ambiente

```bash
cp .env.example .env          # troque a senha
docker compose up -d          # db, api (aplica migrações), martin, titiler
docker compose exec api pytest   # usa o banco iptu_test, não mexe nos dados do mapa
cd web && npm install && npm run dev
```

Abra http://localhost:5173. Para carregar os dados de teste sobre a ortofoto:

```bash
docker compose exec api python -m app.carga_teste
curl -X POST localhost:8000/cruzamento -H 'Content-Type: application/json' -d '{"levantamento_id": 1}'
```

Os dados de teste (`db/teste_ortofoto/`) têm edificações **reais** geradas por IA a partir
da ortofoto (1 pavimento assumido, sem MDS), e lotes e cadastro **sintéticos** com 44 erros
plantados conhecidos (`erros_plantados.csv`). Veja `ferramentas/edificacoes_ia/README.md`.

## Importar dados

```bash
docker compose exec api python -m app.importar lotes /seed/arquivo.gpkg [--campo-inscricao X]
docker compose exec api python -m app.importar edificacoes /seed/arquivo.gpkg --levantamento 1
docker compose exec api python -m app.importar cadastro /seed/cadastro.csv
```

A pasta `db/` do projeto aparece como `/seed` dentro do container. Aceita qualquer formato vetorial lido pelo GDAL (GeoPackage, Shapefile, GeoJSON) com EPSG
definido; reprojeta para `SRID_LOCAL`, corrige geometrias e registra um relatório em `importacao`.

## Ortofoto

O TiTiler lê arquivos de `./data`. Converta a ortofoto para COG e salve como `data/ortofoto.tif`:

```bash
gdal_translate entrada.tif data/ortofoto.tif -of COG -co COMPRESS=JPEG -co QUALITY=85 -co BIGTIFF=IF_SAFER
```

ECW não é lido pelo GDAL livre: peça a exportação em GeoTIFF.

## Estrutura

- `api/migrations/versions/0001_esquema_inicial.py`: tabelas `lote`, `imovel`, `edificacao`, `levantamento`, `divergencia`, `auditoria` (só inclusão, protegida por trigger) e a função `fn_cruzar`.
- `api/app/valor_venal.py`: fórmula da PGV (terreno + construção com depreciação, alíquota por uso), parametrizável por município.
- `api/app/routers/`: `GET /divergencias`, `POST /divergencias/{id}/decisao`, `POST /cruzamento`.
- `api/app/importar.py`: importadores de lotes e edificações (GeoPackage etc.) e do cadastro (CSV).
- `api/app/carga_teste.py`: carrega `db/teste_ortofoto/`; o teste confere que o cruzamento acha exatamente os 44 erros plantados.
- `ferramentas/edificacoes_ia/`: segmentação de telhados por IA (SAM 2.1), gabarito e geração do cadastro sintético.
- `ferramentas/modelo_3d/`: alturas das edificações (Open Buildings 2.5D ou MDS do voo) e processamento das fotos brutas no OpenDroneMap (MDS, MDT, malha 3D em 3D Tiles).
- `web/`: lista de divergências, mapa com ortofoto, lotes e edificações, botões de decisão e visão 3D (edificações extrudadas e malha do voo).

## Próximos passos

1. Importador do cadastro (CSV com mapeamento de colunas) e relatório de qualidade.
2. Pavimentos a partir do MDS (hoje 1 pavimento assumido; altura de teste vem do Open Buildings 2.5D) e gabarito completo de 2 quadras no QGIS. Pipeline pronto em `ferramentas/modelo_3d/`, falta receber as fotos brutas do voo.
3. Autenticação com perfis (gestor, fiscal, consulta) e 2FA.
4. Cálculo do valor venal ligado às divergências e exportação no layout do tributário.
