from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db import get_conn

router = APIRouter(prefix="/cruzamento", tags=["cruzamento"])


class PedidoCruzamento(BaseModel):
    levantamento_id: int
    tolerancia: float = Field(0.10, ge=0, le=1)
    area_minima_m2: float = Field(12, ge=0)


@router.post("")
def cruzar(p: PedidoCruzamento, conn: Connection = Depends(get_conn)) -> dict[str, int]:
    n = conn.execute(text("SELECT fn_cruzar(:lev, :tol, :amin)"),
                     {"lev": p.levantamento_id, "tol": p.tolerancia,
                      "amin": p.area_minima_m2}).scalar_one()
    return {"divergencias_geradas_ou_atualizadas": n}
