from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.routers import cruzamento, divergencias

app = FastAPI(title="IPTU Geo", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(divergencias.router)
app.include_router(cruzamento.router)

# Saídas do voo (malha 3D em 3D Tiles, MDS, nuvem) ficam em ./data, montado em /data.
# check_dir=False: nos testes a pasta pode não existir.
app.mount("/arquivos", StaticFiles(directory=settings.pasta_dados, check_dir=False), name="arquivos")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
