"""API web: recebe um PGN, analisa em segundo plano e serve a tela.

Fluxo:
  POST /api/analyze          -> começa a análise e devolve {"job_id", "total"}
  GET  /api/analyze/{job_id} -> devolve o progresso e, quando termina, o resultado

A análise pode levar de alguns segundos a minutos, então ela roda em uma thread
separada e a tela fica perguntando o andamento (isso permite a barra de progresso).
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analysis import AnalysisError, analyze_pgn, count_plies

BASE_DIR = Path(__file__).resolve().parent.parent

MAX_JOBS = 50            # quantas análises ficam guardadas na memória
JOB_TTL_SECONDS = 3600   # depois de 1 hora a análise é descartada
MAX_PARALLEL = 2         # quantas análises rodam ao mesmo tempo (cada uma abre um Stockfish)

app = FastAPI(title="Analisador de Xadrez")

JOBS: "OrderedDict[str, dict]" = OrderedDict()
JOBS_LOCK = threading.Lock()
ENGINE_SLOTS = threading.BoundedSemaphore(MAX_PARALLEL)


class AnalyzeRequest(BaseModel):
    pgn: str = Field(min_length=1, max_length=200_000)
    depth: int = Field(default=14, ge=6, le=22)  # profundidade da engine


def _update_job(job_id: str, **campos) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job.update(campos)


def _cleanup_jobs() -> None:
    """Remove análises antigas (chamar com JOBS_LOCK já travado)."""
    agora = time.time()
    for job_id in [j for j, v in JOBS.items() if agora - v["created"] > JOB_TTL_SECONDS]:
        del JOBS[job_id]
    while len(JOBS) > MAX_JOBS:
        JOBS.popitem(last=False)


def _run_job(job_id: str, pgn: str, depth: int) -> None:
    def on_progress(done: int, total: int) -> None:
        _update_job(job_id, done=done, total=total)

    try:
        with ENGINE_SLOTS:  # espera a vez se já houver análises demais rodando
            result = analyze_pgn(pgn, depth=depth, progress=on_progress)
        _update_job(job_id, status="done", result=result)
    except AnalysisError as erro:
        _update_job(job_id, status="error", error=str(erro))
    except Exception as erro:  # qualquer outro problema vira uma mensagem na tela
        _update_job(job_id, status="error", error=f"Erro inesperado: {erro}")


@app.post("/api/analyze", status_code=202)
def start_analysis(req: AnalyzeRequest):
    try:
        plies = count_plies(req.pgn)  # valida o PGN já aqui, para errar rápido
    except AnalysisError as erro:
        raise HTTPException(status_code=400, detail=str(erro))

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "running", "done": 0, "total": plies + 1,
            "created": time.time(), "result": None, "error": None,
        }
        _cleanup_jobs()
    threading.Thread(target=_run_job, args=(job_id, req.pgn, req.depth), daemon=True).start()
    return {"job_id": job_id, "total": plies + 1}


@app.get("/api/analyze/{job_id}")
def get_analysis(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Análise não encontrada (ou expirou).")
        return {
            "status": job["status"], "done": job["done"], "total": job["total"],
            "result": job["result"], "error": job["error"],
        }


@app.middleware("http")
async def no_cache_for_pages(request: Request, call_next):
    """Evita que o navegador use uma versão antiga da tela depois de atualizar."""
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# Serve a tela (static/index.html). Fica por último para não cobrir a rota /api.
app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
