from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
