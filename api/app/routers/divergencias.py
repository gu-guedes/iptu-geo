import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db import get_conn

router = APIRouter(prefix="/divergencias", tags=["divergências"])

Status = Literal["pendente", "confirmada", "descartada"]


class Divergencia(BaseModel):
    id: int
    tipo: str
    status: Status
    lote_id: int
    imovel_id: int | None
    inscricao: str | None
    inscricao_lote: str | None
    endereco: str | None
    area_cadastro_m2: float | None
    area_medida_m2: float | None
    observacao: str | None
    centro: tuple[float, float]  # lon, lat


class Decisao(BaseModel):
    status: Literal["confirmada", "descartada"]
    observacao: str | None = None
    usuario: str  # TODO: vem do token de autenticação


@router.get("", response_model=list[Divergencia])
def listar(status: Status | None = None, limite: int = 200,
           conn: Connection = Depends(get_conn)):
    rows = conn.execute(text("""
        SELECT d.id, d.tipo, d.status, d.lote_id, d.imovel_id, i.inscricao, l.inscricao_lote, i.endereco,
               d.area_cadastro_m2, d.area_medida_m2, d.observacao,
               ST_X(ST_PointOnSurface(l.geom_wgs)) AS lon,
               ST_Y(ST_PointOnSurface(l.geom_wgs)) AS lat
        FROM divergencia d
        JOIN lote l ON l.id = d.lote_id
        LEFT JOIN imovel i ON i.id = d.imovel_id
        WHERE (CAST(:status AS text) IS NULL OR d.status = :status)
        ORDER BY ABS(COALESCE(d.area_medida_m2, 0) - COALESCE(d.area_cadastro_m2, 0)) DESC
        LIMIT :limite
    """), {"status": status, "limite": limite}).mappings()
    return [Divergencia(**{k: v for k, v in r.items() if k not in ("lon", "lat")},
                        centro=(r["lon"], r["lat"])) for r in rows]


@router.post("/{divergencia_id}/decisao", response_model=Divergencia)
def decidir(divergencia_id: int, decisao: Decisao, conn: Connection = Depends(get_conn)):
    antes = conn.execute(text(
        "SELECT status, observacao FROM divergencia WHERE id = :id FOR UPDATE"
    ), {"id": divergencia_id}).mappings().first()
    if antes is None:
        raise HTTPException(404, "divergência não encontrada")
    if antes["status"] != "pendente":
        raise HTTPException(409, f"divergência já está {antes['status']}")

    conn.execute(text("""
        UPDATE divergencia
        SET status = :status, observacao = :obs, decidido_por = :usuario, decidido_em = now()
        WHERE id = :id
    """), {"status": decisao.status, "obs": decisao.observacao,
           "usuario": decisao.usuario, "id": divergencia_id})

    conn.execute(text("""
        INSERT INTO auditoria (usuario, acao, entidade, entidade_id, antes, depois)
        VALUES (:usuario, 'decidir', 'divergencia', :id, CAST(:antes AS jsonb), CAST(:depois AS jsonb))
    """), {"usuario": decisao.usuario, "id": divergencia_id,
           "antes": json.dumps(dict(antes)),
           "depois": json.dumps({"status": decisao.status, "observacao": decisao.observacao})})

    return next(d for d in listar(status=None, limite=100000, conn=conn) if d.id == divergencia_id)
