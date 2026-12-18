# Modelo 3D da cidade

Duas fontes de altura e uma visão 3D no mapa do sistema:

| Fonte | O que dá | Precisão | Serve para IPTU? |
| --- | --- | --- | --- |
| Google Open Buildings 2.5D (`alturas.py open-buildings`) | altura por edificação, sem voo | 4 m efetivos, erro de ~1,5 m medido só no hemisfério norte; ano mais recente 2023 | Não. Só para testar a tela 3D |
| Fotos brutas do voo no OpenDroneMap (`processar_voo.py` + `alturas.py mds`) | MDS, MDT, malha 3D texturizada (3D Tiles), nuvem de pontos | resolução do voo (cm) | Sim, como indício de pavimento para o fiscal conferir |

No front, os botões **Edificações 3D** (extrusão pela `altura_m`) e **Malha do voo**
(3D Tiles do ODM, desenhado pelo deck.gl dentro do MapLibre) ficam no canto do mapa.

## Resultado na área de teste (Rua João Pereira Neto)

`db/teste_ortofoto/edificacoes_ia.gpkg` já tem `altura_m`, `altura_fonte` e
`pavimentos_estimados` vindos do Open Buildings 2.5D de 2023:

- 268 edificações; 215 com altura, 53 sem valor (pequenas demais para os 4 m do dado) e com 3,5 m padrão.
- Altura p10/p50/p90 = 3,5 / 5,0 / 6,5 m; máximo 8 m.
- Estimativa: 154 com 1 pavimento e 114 com 2. **Não confiar**: 4 m de resolução mistura
  telhado, quintal e árvore. A coluna `pavimentos` (usada no cruzamento) continua 1.

```bash
python alturas.py --edificacoes ../../db/teste_ortofoto/edificacoes_ia.gpkg \
  --saida ../../db/teste_ortofoto/edificacoes_ia.gpkg open-buildings --ano 2023
```

O recorte é baixado direto do bucket público `open-buildings-temporal-data` (só a janela
da área, alguns MB), sem conta no Earth Engine.

## Com as fotos do Breno

Requisitos: Docker e espaço em disco (cerca de 10 vezes o tamanho das fotos).

```bash
python processar_voo.py --fotos D:/voos/jpn/fotos --projeto D:/odm --nome jpn --qualidade rapido \
  --gcp D:/voos/jpn/gcp_list.txt --copiar-para ../../data/voos/teste
python alturas.py --edificacoes ../../db/teste_ortofoto/edificacoes_ia.gpkg --saida edificacoes_mds.gpkg \
  mds --mds ../../data/voos/teste/dsm.tif --mdt ../../data/voos/teste/dtm.tif
```

- `rapido` confere se as fotos fecham um modelo; `normal` e `alta` são para entrega
  (`alta` pede 32 GB de RAM ou mais para algumas centenas de fotos).
- Qualquer opção extra do ODM pode ir no fim da linha (ex.: `--max-concurrency 8`).
- O front procura a malha em `data/voos/teste/3d_tiles/model/tileset.json` (constante `MALHA_3D` em `web/src/App.tsx`).
- Se o software do Breno (Metashape, Pix4D) já gera MDS e MDT, pule o ODM e use `alturas.py mds` direto.
- Ao copiar, o `tileset.json` da malha é ajustado para o MapLibre + deck.gl: o Obj2Tiles do
  ODM 3.5 grava as caixas envolventes num eixo diferente do conteúdo (o deck.gl descartava
  tiles visíveis) e a malha na altitude real (flutuava centenas de metros acima do mapa).
  A malha é abaixada pela mediana do MDT. Em terreno muito inclinado ainda sobra diferença
  de alguns metros entre a malha e o mapa plano.

### Teste feito com um voo público

O pipeline foi rodado de ponta a ponta com o conjunto aberto `odm_data_aukerman`
(77 fotos de um parque em Ohio): perfil `rapido`, 4 núcleos, **20 min**, saiu ortofoto
(24 MB), MDS e MDT a 20 cm, nuvem (17 MB) e malha em 3D Tiles, que abriu no botão
**Malha do voo**. Para o voo do Breno, conte com algo proporcional ao número de fotos.

### O que pedir ao Breno

1. **Fotos brutas** do voo de 19/11/2026, como saíram do drone: JPGs originais, sem
   redimensionar nem recomprimir, com o EXIF (GPS, câmera) intacto. Pode ser por link do Google Drive.
2. **Pontos de controle (GCP)**: a lista com nome, E, N, altitude e EPSG de cada ponto e, se ele
   tiver, em quais fotos cada ponto aparece (coluna e linha do pixel). Se o drone for RTK/PPK,
   dizer se as fotos já estão com a posição corrigida.
3. **Ficha do voo**: drone e câmera, altura de voo, sobreposição frontal e lateral, se houve fotos oblíquas.
4. **MDS e MDT**, se o software dele já gerar (GeoTIFF, mesma grade, EPSG:31983 ou 32723).
5. **Para o próximo voo**, se quisermos 3D de fachada: sobreposição de 80 % frontal e 70 % lateral,
   grade cruzada (duas passadas perpendiculares) e uma passada com a câmera inclinada a 45-60°.
   Só com fotos verticais o telhado e a altura saem bons, mas as paredes ficam borradas.

### Visão de rua (360°)

Fica para depois. Caminho previsto: câmera 360° ou celular com o app do Mapillary, e
Panoramax para hospedar por conta própria.
