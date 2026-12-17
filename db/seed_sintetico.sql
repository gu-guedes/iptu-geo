-- Dados sintéticos para desenvolvimento: uma quadra com 8 lotes de 12 x 25 m,
-- perto da área da ortofoto de teste (UTM 23S). Os erros do cadastro são conhecidos,
-- então dá para medir se o cruzamento encontra todos.
--
-- Lote  Cadastro      Voo            Esperado
-- 1     120 m²        120 m²         nada
-- 2     120 m²        180 m²         ampliacao_nao_declarada
-- 3     0 (terreno)   100 m²         edificacao_nova
-- 4     sem inscrição 80 m²          lote_sem_inscricao
-- 5     200 m²        2 x 100 m²     nada (2 pavimentos)
-- 6     150 m²        100 m²         area_menor
-- 7     100 m²        105 m²         nada (dentro da tolerância de 10%)
-- 8     0 (terreno)   6 m²           nada (abaixo da área mínima)

BEGIN;

TRUNCATE divergencia, edificacao, imovel, lote, levantamento RESTART IDENTITY CASCADE;

INSERT INTO levantamento (data_voo, descricao, resolucao_cm)
VALUES ('2026-11-19', 'Sintético para testes', 2);

INSERT INTO lote (inscricao_lote, quadra, geom)
SELECT 'Q01-L' || lpad(n::text, 2, '0'), 'Q01',
       ST_Multi(ST_MakeEnvelope(475850 + (n - 1) * 12, 7651000,
                                475850 + n * 12,       7651025, 31983))
FROM generate_series(1, 8) AS n;

INSERT INTO imovel (inscricao, lote_id, endereco, area_terreno_m2, area_construida_m2, uso, padrao)
VALUES
  ('01.01.001', 1, 'Rua Exemplo, 10', 300, 120, 'residencial', 'medio'),
  ('01.01.002', 2, 'Rua Exemplo, 22', 300, 120, 'residencial', 'medio'),
  ('01.01.003', 3, 'Rua Exemplo, 34', 300,   0, 'terreno',     'medio'),
  ('01.01.005', 5, 'Rua Exemplo, 58', 300, 200, 'residencial', 'alto'),
  ('01.01.006', 6, 'Rua Exemplo, 70', 300, 150, 'residencial', 'medio'),
  ('01.01.007', 7, 'Rua Exemplo, 82', 300, 100, 'comercial',   'medio'),
  ('01.01.008', 8, 'Rua Exemplo, 94', 300,   0, 'terreno',     'medio');

-- Edificação = retângulo de 10 m de largura no fundo do lote, com a profundidade
-- que dá a área desejada.
INSERT INTO edificacao (levantamento_id, geom, pavimentos)
SELECT 1,
       ST_Multi(ST_MakeEnvelope(475850 + (lote - 1) * 12 + 1, 7651001,
                                475850 + (lote - 1) * 12 + 11, 7651001 + area / 10.0, 31983)),
       pav
FROM (VALUES (1, 120, 1), (2, 180, 1), (3, 100, 1), (4, 80, 1),
             (5, 100, 2), (6, 100, 1), (7, 105, 1)) AS v(lote, area, pav);

-- Lote 8: abrigo de 2 x 3 m
INSERT INTO edificacao (levantamento_id, geom)
VALUES (1, ST_Multi(ST_MakeEnvelope(475935, 7651001, 475937, 7651004, 31983)));

COMMIT;
