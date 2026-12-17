"""Esquema inicial: cadastro, levantamento, divergências e auditoria.

Revision ID: 0001
Revises:
Create Date: 2026-12-17
"""
from alembic import op

from app.config import settings

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SRID = int(settings.srid_local)

UPGRADE = f"""
CREATE EXTENSION IF NOT EXISTS postgis;

-- Cada carga de dados (cadastro da prefeitura ou levantamento aéreo) fica registrada.
CREATE TABLE importacao (
    id          bigserial PRIMARY KEY,
    tipo        text NOT NULL CHECK (tipo IN ('cadastro', 'levantamento', 'lotes')),
    arquivo     text NOT NULL,
    criado_em   timestamptz NOT NULL DEFAULT now(),
    linhas      integer,
    relatorio   jsonb NOT NULL DEFAULT '{{}}'::jsonb
);

CREATE TABLE levantamento (
    id             bigserial PRIMARY KEY,
    data_voo       date NOT NULL,
    descricao      text,
    resolucao_cm   numeric(5,2),
    ortofoto_cog   text,           -- caminho do COG servido pelo TiTiler
    mds_cog        text,           -- modelo digital de superfície
    importacao_id  bigint REFERENCES importacao(id)
);

-- Parcela territorial (lote). Geometria no SRID local, em metros.
CREATE TABLE lote (
    id              bigserial PRIMARY KEY,
    inscricao_lote  text UNIQUE,
    quadra          text,
    geom            geometry(MultiPolygon, {SRID}) NOT NULL,
    geom_wgs        geometry(MultiPolygon, 4326)
                    GENERATED ALWAYS AS (ST_Transform(geom, 4326)) STORED,
    area_m2         double precision GENERATED ALWAYS AS (ST_Area(geom)) STORED
);
CREATE INDEX lote_geom_gix ON lote USING gist (geom);
CREATE INDEX lote_geom_wgs_gix ON lote USING gist (geom_wgs);

-- Unidade tributária (inscrição do IPTU). Um lote pode ter várias (condomínio).
CREATE TABLE imovel (
    id                  bigserial PRIMARY KEY,
    inscricao           text NOT NULL UNIQUE,
    cib                 text UNIQUE,   -- Cadastro Imobiliário Brasileiro (LC 214/2025)
    lote_id             bigint REFERENCES lote(id),
    endereco            text,
    area_terreno_m2     double precision,
    area_construida_m2  double precision NOT NULL DEFAULT 0,
    uso                 text,
    padrao              text,
    ano_construcao      integer,
    contribuinte_nome   text,          -- dado pessoal: só perfis fiscal/gestor
    contribuinte_doc    text,          -- dado pessoal: só perfis fiscal/gestor
    importacao_id       bigint REFERENCES importacao(id),
    atualizado_em       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX imovel_lote_idx ON imovel (lote_id);

-- Edificação medida no levantamento (projeção de cobertura).
CREATE TABLE edificacao (
    id               bigserial PRIMARY KEY,
    levantamento_id  bigint NOT NULL REFERENCES levantamento(id),
    lote_id          bigint REFERENCES lote(id),
    geom             geometry(MultiPolygon, {SRID}) NOT NULL,
    geom_wgs         geometry(MultiPolygon, 4326)
                     GENERATED ALWAYS AS (ST_Transform(geom, 4326)) STORED,
    altura_m         double precision,
    pavimentos       integer NOT NULL DEFAULT 1 CHECK (pavimentos >= 1),
    area_m2          double precision GENERATED ALWAYS AS (ST_Area(geom)) STORED
);
CREATE INDEX edificacao_geom_gix ON edificacao USING gist (geom);
CREATE INDEX edificacao_geom_wgs_gix ON edificacao USING gist (geom_wgs);

CREATE TABLE divergencia (
    id                  bigserial PRIMARY KEY,
    levantamento_id     bigint NOT NULL REFERENCES levantamento(id),
    lote_id             bigint NOT NULL REFERENCES lote(id),
    imovel_id           bigint REFERENCES imovel(id),
    tipo                text NOT NULL CHECK (tipo IN (
                            'ampliacao_nao_declarada', 'edificacao_nova',
                            'area_menor', 'lote_sem_inscricao', 'uso_divergente')),
    area_cadastro_m2    double precision,
    area_medida_m2      double precision,
    impacto_estimado    numeric(14,2),     -- variação anual de IPTU, R$
    status              text NOT NULL DEFAULT 'pendente'
                        CHECK (status IN ('pendente', 'confirmada', 'descartada')),
    observacao          text,
    decidido_por        text,
    decidido_em         timestamptz,
    criado_em           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (levantamento_id, lote_id, tipo)
);
CREATE INDEX divergencia_status_idx ON divergencia (status);

CREATE VIEW v_divergencia_mapa AS
SELECT d.id, d.tipo, d.status, d.imovel_id, l.geom_wgs
FROM divergencia d
JOIN lote l ON l.id = d.lote_id;

-- Trilha de auditoria: só aceita INSERT.
CREATE TABLE auditoria (
    id           bigserial PRIMARY KEY,
    ocorrido_em  timestamptz NOT NULL DEFAULT now(),
    usuario      text NOT NULL,
    acao         text NOT NULL,
    entidade     text NOT NULL,
    entidade_id  bigint,
    antes        jsonb,
    depois       jsonb
);

CREATE FUNCTION fn_auditoria_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'auditoria é somente inclusão';
END $$;

CREATE TRIGGER auditoria_imutavel
BEFORE UPDATE OR DELETE OR TRUNCATE ON auditoria
FOR EACH STATEMENT EXECUTE FUNCTION fn_auditoria_imutavel();

-- Motor de cruzamento: compara a área construída do cadastro com a medida no voo, por lote.
-- tolerancia = fração aceita sem gerar divergência (0.10 = 10%).
-- area_minima_m2 = menor construção considerada (descarta caixas d'água, abrigos etc.).
CREATE FUNCTION fn_cruzar(p_levantamento bigint,
                          tolerancia double precision DEFAULT 0.10,
                          area_minima_m2 double precision DEFAULT 12)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
    n integer;
BEGIN
    WITH medido AS (
        SELECT l.id AS lote_id,
               COALESCE(SUM(ST_Area(ST_Intersection(e.geom, l.geom)) * e.pavimentos), 0) AS area_medida
        FROM lote l
        LEFT JOIN edificacao e
               ON e.levantamento_id = p_levantamento
              AND ST_Intersects(e.geom, l.geom)
              AND ST_Area(e.geom) >= area_minima_m2
        GROUP BY l.id
    ),
    cadastro AS (
        SELECT lote_id,
               SUM(area_construida_m2) AS area_cadastro,
               COUNT(*) AS n_imoveis,
               MIN(id) AS imovel_id
        FROM imovel
        WHERE lote_id IS NOT NULL
        GROUP BY lote_id
    ),
    comparado AS (
        SELECT m.lote_id, c.imovel_id, c.n_imoveis,
               COALESCE(c.area_cadastro, 0) AS area_cadastro,
               m.area_medida,
               CASE
                   WHEN c.lote_id IS NULL AND m.area_medida > 0
                        THEN 'lote_sem_inscricao'
                   WHEN COALESCE(c.area_cadastro, 0) = 0 AND m.area_medida > 0
                        THEN 'edificacao_nova'
                   WHEN m.area_medida > c.area_cadastro * (1 + tolerancia)
                        THEN 'ampliacao_nao_declarada'
                   WHEN m.area_medida < c.area_cadastro * (1 - tolerancia)
                        THEN 'area_menor'
               END AS tipo
        FROM medido m
        LEFT JOIN cadastro c ON c.lote_id = m.lote_id
    )
    INSERT INTO divergencia (levantamento_id, lote_id, imovel_id, tipo,
                             area_cadastro_m2, area_medida_m2)
    SELECT p_levantamento, lote_id, imovel_id, tipo, area_cadastro, area_medida
    FROM comparado
    WHERE tipo IS NOT NULL
    ON CONFLICT (levantamento_id, lote_id, tipo) DO UPDATE
        SET area_cadastro_m2 = EXCLUDED.area_cadastro_m2,
            area_medida_m2   = EXCLUDED.area_medida_m2
        WHERE divergencia.status = 'pendente';

    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;
"""

DOWNGRADE = """
DROP FUNCTION IF EXISTS fn_cruzar(bigint, double precision, double precision);
DROP TABLE IF EXISTS auditoria;
DROP FUNCTION IF EXISTS fn_auditoria_imutavel();
DROP VIEW IF EXISTS v_divergencia_mapa;
DROP TABLE IF EXISTS divergencia, edificacao, imovel, lote, levantamento, importacao;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
