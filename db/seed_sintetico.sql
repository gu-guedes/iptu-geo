-- Dados sintéticos para desenvolvimento, posicionados sobre uma quadra real da
-- ortofoto de teste (voo de 19/11/2026, UTM 23S): 8 lotes de 8 x 22 m ao longo do
-- lado leste da rua que corta a quadra no sentido NNO-SSE.
--
-- Os lotes seguem o alinhamento da rua, mas as divisas e as edificações são
-- SINTÉTICAS: retângulos de 6 m de frente recuados 2 m do alinhamento, com a área
-- que cada cenário pede. Não coincidem com os telhados reais.
--
-- Lote  Cadastro      Voo            Esperado
-- 1      90 m²         90 m²         nada
-- 2      80 m²        120 m²         ampliacao_nao_declarada
-- 3       0 (terreno)  72 m²         edificacao_nova
-- 4     sem inscrição  60 m²         lote_sem_inscricao
-- 5     180 m²        2 x 90 m²      nada (2 pavimentos)
-- 6     110 m²         72 m²         area_menor
-- 7     100 m²        105 m²         nada (dentro da tolerância de 10 por cento)
-- 8       0 (terreno)   6 m²         nada (abaixo da área mínima)

BEGIN;

TRUNCATE divergencia, edificacao, imovel, lote, levantamento RESTART IDENTITY CASCADE;

-- Retângulo no sistema da quadra: s ao longo da rua (sentido SSE), t para dentro do lote.
-- Origem no alinhamento predial, canto norte do lote 1.
CREATE FUNCTION pg_temp.ret(s0 float8, s1 float8, t0 float8, t1 float8)
RETURNS geometry LANGUAGE sql IMMUTABLE AS $$
    WITH o AS (SELECT 476024.91 AS ax, 7650991.43 AS ay,
                      0.447214 AS ux, -0.894427 AS uy,     -- direção da rua
                      0.894427 AS vx,  0.447214 AS vy)     -- perpendicular, para dentro
    SELECT ST_Multi(ST_SetSRID(ST_MakePolygon(ST_MakeLine(ARRAY[
        ST_MakePoint(ax + s0*ux + t0*vx, ay + s0*uy + t0*vy),
        ST_MakePoint(ax + s1*ux + t0*vx, ay + s1*uy + t0*vy),
        ST_MakePoint(ax + s1*ux + t1*vx, ay + s1*uy + t1*vy),
        ST_MakePoint(ax + s0*ux + t1*vx, ay + s0*uy + t1*vy),
        ST_MakePoint(ax + s0*ux + t0*vx, ay + s0*uy + t0*vy)])), 31983))
    FROM o
$$;

INSERT INTO levantamento (data_voo, descricao, resolucao_cm, ortofoto_cog)
VALUES ('2026-11-19', 'Ortofoto de teste com edificações sintéticas', 2, '/data/ortofoto.tif');

INSERT INTO lote (inscricao_lote, quadra, geom)
SELECT 'Q01-L' || lpad(n::text, 2, '0'), 'Q01', pg_temp.ret((n - 1) * 8, n * 8, 0, 22)
FROM generate_series(1, 8) AS n;

INSERT INTO imovel (inscricao, lote_id, endereco, area_terreno_m2, area_construida_m2, uso, padrao)
VALUES
  ('01.01.001', 1, 'Rua Exemplo, 10', 176,  90, 'residencial', 'medio'),
  ('01.01.002', 2, 'Rua Exemplo, 18', 176,  80, 'residencial', 'medio'),
  ('01.01.003', 3, 'Rua Exemplo, 26', 176,   0, 'terreno',     'medio'),
  ('01.01.005', 5, 'Rua Exemplo, 42', 176, 180, 'residencial', 'alto'),
  ('01.01.006', 6, 'Rua Exemplo, 50', 176, 110, 'residencial', 'medio'),
  ('01.01.007', 7, 'Rua Exemplo, 58', 176, 100, 'comercial',   'medio'),
  ('01.01.008', 8, 'Rua Exemplo, 66', 176,   0, 'terreno',     'medio');

-- Edificação: 6 m de frente (1 m de cada divisa lateral), recuo frontal de 2 m,
-- profundidade = área / 6.
INSERT INTO edificacao (levantamento_id, geom, pavimentos)
SELECT 1, pg_temp.ret((lote - 1) * 8 + 1, (lote - 1) * 8 + 7, 2, 2 + area / 6.0), pav
FROM (VALUES (1, 90, 1), (2, 120, 1), (3, 72, 1), (4, 60, 1),
             (5, 90, 2), (6, 72, 1), (7, 105, 1)) AS v(lote, area, pav);

-- Lote 8: abrigo de 2 x 3 m
INSERT INTO edificacao (levantamento_id, geom)
VALUES (1, pg_temp.ret(7 * 8 + 3, 7 * 8 + 5, 15, 18));

COMMIT;
