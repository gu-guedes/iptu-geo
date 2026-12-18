# Edificações por IA a partir da ortofoto

Gera os polígonos de edificação (projeção da cobertura) direto da ortofoto, sem MDS,
com o SAM 2.1 (Segment Anything) e regras de cor e forma. O resultado de teste está
em `db/teste_ortofoto/edificacoes_ia.gpkg` e é carregado por `python -m app.carga_teste`.

## Resultado na ortofoto de teste (voo de 19/11/2026)

- Área útil: 4,3 ha (`area_util.geojson`); as bordas leste e sul, distorcidas, ficam de fora.
- 268 edificações, 17.421 m² de projeção de cobertura.
- **Pavimentos: 1 para todas, assumido.** Sem MDS não há altura. Sobrado vai aparecer
  como "área menor" no cruzamento até chegar o MDS.
- Processamento: 18 blocos de 1024 px a 8 cm, cerca de 4 min por bloco em CPU de 4 núcleos
  (72 min no total); o pós-processamento leva cerca de 1 min.

### Erro medido

| Gabarito | Edificações | Área gabarito | Área IA | Erro total | Erro por edificação | IoU |
| --- | --- | --- | --- | --- | --- | --- |
| `gabarito_preliminar.geojson` (desenhado sobre a ortofoto, precisão ~0,3 m) | 4 | 638 m² | 691 m² | +8,3 % | -2 % a +23 % | 0,69 a 0,86 |
| `gabarito_dxf_breno.geojson` (4 polígonos do DESENHO1.DXF) | 4 | 363 m² | 324 m² | -10,7 % | -30 % a +10 % | 0,65 a 0,92 |

Leitura: no agregado o erro fica em torno de 10 %, mas por edificação passa de 20 % em
metade dos casos. Os erros vêm de (a) beirais e platibandas somados à projeção, (b) telhados
vizinhos colados que o SAM junta ou separa no lugar errado e (c) telhados cinza perdidos
(a revocação é visivelmente menor em telhado de fibrocimento escuro). Com a tolerância
padrão de 10 % do `fn_cruzar`, dados reais vão gerar muitos falsos positivos: o fiscal
confirma no mapa, e vale calibrar a tolerância depois do gabarito completo.

Os 4 polígonos do DXF podem ser lotes, e não edificações; o desenho não diz.
O lote de 113,96 m² e a casa de 26,12 m² do mesmo DXF caem no meio da rua na ortofoto
(cerca de 8 m e alguns graus de rotação fora), enquanto o conjunto de 365 m² bate com os
telhados em cerca de 0,5 m. Como os voos usam GCP e RTK, a suspeita é do desenho do lote,
não da ortofoto.

### Gabarito definitivo (a fazer no QGIS)

1. Abra a ortofoto em 2 cm e crie um GeoPackage `gabarito.gpkg` em EPSG:31983 com duas camadas:
   `edificacoes` (polígonos, campo `nome`) e `regiao` (o contorno das quadras desenhadas).
2. Desenhe **todas** as edificações de 1 ou 2 quadras inteiras dentro da área útil.
3. Rode `python avaliar_gabarito.py --gabarito gabarito.gpkg --camada-gabarito edificacoes --ia ../../db/teste_ortofoto/edificacoes_ia.gpkg`.
   Com a camada `regiao`, sai também precisão, revocação e F1 por área.

## Como refazer

```cmd
python -m venv .venv
.venv\Scripts\activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
python segmentar.py --orto ortofoto.tif --aoi area_util.geojson --gsd 0.08 --orto-saida orto8.tif --blocos blocos
python pos_processar.py --blocos blocos --orto orto8.tif --aoi area_util.geojson --saida ..\..\db\teste_ortofoto\edificacoes_ia.gpkg --descartes descartes.gpkg
python gerar_cadastro_sintetico.py --edificacoes ..\..\db\teste_ortofoto\edificacoes_ia.gpkg --aoi area_util.geojson --saida ..\..\db\teste_ortofoto
```

`descartes.gpkg` mostra no QGIS tudo o que o SAM achou e foi descartado, com o motivo
(vegetação, carro, terra, piscina, sombra, forma irregular, cortada no bloco).

## Arquivos

- `segmentar.py`: reamostra a ortofoto e roda o SAM 2.1 em blocos com sobreposição.
- `pos_processar.py`: regras de classificação, resolução de sobreposições, limpeza, regularização e recorte.
- `gerar_cadastro_sintetico.py`: quadras, lotes por tesselação e cadastro com erros plantados.
- `avaliar_gabarito.py`: erro da IA contra um gabarito.
- `area_util.geojson`, `gabarito_preliminar.geojson`, `gabarito_dxf_breno.geojson` (EPSG:32723).
