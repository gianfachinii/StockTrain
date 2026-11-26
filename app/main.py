"""API e servidor da interface local do StockTrain."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import chess
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .engine import AnalysisError
from .imports import ProviderError, recent_games
from .jobs import Jobs, QueueFull
from .storage import Storage

BASE_DIR = Path(__file__).resolve().parent.parent
EXERCISE_LABELS = {"inaccuracy", "mistake", "miss", "blunder"}


@asynccontextmanager
async def lifespan(app):
    storage = Storage()
    storage.initialize()
    app.state.jobs = Jobs(storage)
    try:
        yield
    finally:
        app.state.jobs.close()


app = FastAPI(title="StockTrain", lifespan=lifespan)


class AnalyzeRequest(BaseModel):
    pgn: str = Field(min_length=1, max_length=200_000)
    depth: int = Field(default=14, ge=6, le=22)
    multipv: int = Field(default=2, ge=1, le=5)
    adaptive: bool = True


class PositionRequest(BaseModel):
    fen: str = Field(max_length=128)
    uci: str | None = Field(default=None, max_length=5)


class AttemptRequest(BaseModel):
    uci: str = Field(pattern=r"^[a-h][1-8][a-h][1-8][qrbn]?$")


@app.post("/api/analyze", status_code=202)
def start_analysis(req: AnalyzeRequest, request: Request):
    try:
        key, total = request.app.state.jobs.submit(req.pgn, req.depth, req.multipv, req.adaptive)
    except AnalysisError as exc:
        raise HTTPException(400, str(exc)) from exc
    except QueueFull as exc:
        raise HTTPException(429, "Fila cheia. Aguarde uma análise terminar.") from exc
    return {"job_id": key, "total": total}


@app.get("/api/analyze/{job_id}")
def get_analysis(job_id: str, request: Request):
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "Análise não encontrada ou expirada.")
    return job


@app.delete("/api/analyze/{job_id}", status_code=202)
def cancel_analysis(job_id: str, request: Request):
    if not request.app.state.jobs.cancel(job_id):
        raise HTTPException(409, "A análise não está na fila nem em execução.")
    return {"cancel_requested": True}


@app.get("/api/history")
def history(request: Request, offset: int = Query(0, ge=0, le=100000)):
    return request.app.state.jobs.storage.history(offset)


@app.get("/api/import/{source}/{username}")
def import_games(source: Literal["chesscom", "lichess"], username: str):
    try:
        return recent_games(source, username)
    except ProviderError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@app.post("/api/position")
def position(req: PositionRequest):
    try:
        board = chess.Board(req.fen)
        if not board.is_valid():
            raise ValueError
        san = None
        captured = None
        mover = "white" if board.turn else "black"
        if req.uci:
            move = board.parse_uci(req.uci)
            if not move or board.is_game_over():
                raise ValueError
            san = board.san(move)
            if board.is_capture(move):
                victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
                captured = chess.piece_symbol(victim).upper()
            board.push(move)
    except ValueError as exc:
        raise HTTPException(400, "Posição ou lance inválido.") from exc
    return {"fen": board.fen(), "san": san, "captured": captured, "mover": mover,
            "legal": [] if board.is_game_over() else [m.uci() for m in board.legal_moves]}


@app.post("/api/history/{analysis_id}/exercises/{ply}")
def attempt(analysis_id: str, ply: int, req: AttemptRequest, request: Request):
    storage = request.app.state.jobs.storage
    result = storage.result(analysis_id)
    if result is None or not 1 <= ply <= len(result["moves"]):
        raise HTTPException(404, "Posição não encontrada.")
    row = result["moves"][ply - 1]
    if row["label"] not in EXERCISE_LABELS or not row["best_uci"]:
        raise HTTPException(404, "Exercício não encontrado.")
    fen = result["moves"][ply - 2]["fen"] if ply > 1 else result["start_fen"]
    try:
        board = chess.Board(fen)
        move = board.parse_uci(req.uci)
    except ValueError as exc:
        raise HTTPException(400, "O lance precisa ser legal.") from exc
    board.push(move)
    correct = board.is_checkmate() or req.uci in row.get("exercise_moves", [row["best_uci"]])
    player = result["headers"].get(row["color"].title(), "?")
    theme = (row["best_patterns"] or ["Mate perdido" if row["missed_mate"] else row["label"]])[0]
    storage.attempt(analysis_id, ply, player, req.uci, correct, theme)
    return {"correct": correct}


@app.get("/api/dashboard")
def dashboard(request: Request, player: str = Query(min_length=1, max_length=200)):
    return request.app.state.jobs.storage.dashboard(player)


@app.middleware("http")
async def no_cache_for_pages(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
