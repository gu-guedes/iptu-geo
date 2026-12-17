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

Abra http://localhost:5173. Para carregar os dados sintéticos:

```bash
docker compose exec -T db psql -U iptu -d iptu < db/seed_sintetico.sql
curl -X POST localhost:8000/cruzamento -H 'Content-Type: application/json' -d '{"levantamento_id": 1}'
```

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
- `db/seed_sintetico.sql`: 8 lotes sintéticos alinhados a uma quadra real da ortofoto de teste, com 4 erros plantados; o teste confere que o cruzamento acha exatamente esses 4. Lotes e edificações são retângulos, não os telhados reais.
- `web/`: lista de divergências, mapa com ortofoto, lotes e edificações, e botões de decisão.

## Próximos passos

1. Importador do cadastro (CSV com mapeamento de colunas) e relatório de qualidade.
2. Importador do levantamento (GeoPackage de edificações + MDS para pavimentos).
3. Autenticação com perfis (gestor, fiscal, consulta) e 2FA.
4. Cálculo do valor venal ligado às divergências e exportação no layout do tributário.
