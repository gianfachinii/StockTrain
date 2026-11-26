"""Testes do fluxo local e regressões do motor."""

import os
import threading
import time
from urllib.error import HTTPError

import chess
import pytest
from fastapi.testclient import TestClient

from app import imports
from app.analysis import AnalysisError, analyze_pgn, read_game
from app.engine import Cancelled, CancelSignal, EngineSettings, search
from app.jobs import Jobs, QueueFull
from app.main import app
from app.storage import Storage
from app.tactics import patterns, sacrifice, see

PGN = "1. e4 e5 2. Nf3 Nc6 *"
MATE_PGN = """[SetUp "1"]
[FEN "7k/5Q2/6K1/8/8/8/8/8 w - - 0 1"]
[White "Ada"]
[Result "1/2-1/2"]

1. Qe6 1/2-1/2"""


@pytest.mark.parametrize("pgn", [
    "1. e4 e5 2. Ke5 *",
    "1. e4 BOOM *",
    "1. e4 *\n\n1. d4 *",
    "1. e4 (1. d4 *",
    '[FEN "8/8/8/8/8/8/8/8 w - - 0 1"]\n\n1. e4 *',
])
def test_rejects_invalid_pgn(pgn):
    with pytest.raises(AnalysisError):
        read_game(pgn)


def test_accepts_annotations_variations_and_bom():
    _, moves = read_game("\ufeff1.e4!? {início} (1.d4 d5) 1...e5 $2 2.Nf3 *")
    assert [m.uci() for m in moves] == ["e2e4", "e7e5", "g1f3"]


def test_see_excludes_pinned_attacker():
    board = chess.Board("4k3/4n3/8/3Q4/8/8/8/K3R3 b - - 0 1")
    assert see(board, chess.D5, chess.BLACK) == 0
    board.remove_piece_at(chess.E1)
    assert see(board, chess.D5, chess.BLACK) == 9


def test_see_counts_en_passant_and_promotion():
    board = chess.Board("7k/8/8/3pP3/8/8/P7/K7 w - d6 0 1")
    assert see(board, chess.D6, chess.WHITE) == 1
    board = chess.Board("1r5k/P7/8/8/8/8/8/K7 w - - 0 1")
    assert see(board, chess.B8, chess.WHITE) == 13


def test_confirmed_discovered_check_and_pinned_piece():
    board = chess.Board("4k3/8/8/8/8/8/4N3/K3R3 w - - 0 1")
    assert "Xeque descoberto" in patterns(board, board.parse_uci("e2c3"), [])
    board = chess.Board("4k3/4n3/8/8/8/8/3R4/K7 w - - 0 1")
    assert "Cravada absoluta" in patterns(board, board.parse_uci("d2e2"), [])


def test_discovered_attack_uses_confirmed_capture():
    board = chess.Board("6k1/8/8/q7/8/8/N7/R5K1 w - - 0 1")
    move = board.parse_uci("a2c3")
    assert "Ataque descoberto" not in patterns(board, move, [])
    assert "Ataque descoberto" in patterns(board, move, ["g8h8", "a1a5"])


def test_sacrifice_requires_a_legal_acceptance_in_pv():
    board = chess.Board("4k3/8/8/8/2p5/8/8/K2R4 w - - 0 1")
    move = board.parse_uci("d1d3")
    assert sacrifice(board, move, None) == 0
    assert sacrifice(board, move, "c4d3") == 5


def test_position_validates_moves_and_promotions(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKTRAIN_DB", str(tmp_path / "test.sqlite3"))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/workspace.js").status_code == 200
        pos = client.post("/api/position", json={"fen": chess.STARTING_FEN, "uci": "e2e4"})
        assert pos.json()["san"] == "e4"
        assert "e7e5" in pos.json()["legal"]
        board = chess.Board("7k/P7/8/8/8/8/8/K7 w - - 0 1")
        pos = client.post("/api/position", json={"fen": board.fen(), "uci": "a7a8n"})
        assert pos.json()["san"] == "a8=N"
        board = chess.Board("7k/8/8/3pP3/8/8/8/K7 w - d6 0 1")
        pos = client.post("/api/position", json={"fen": board.fen(), "uci": "e5d6"})
        assert pos.json()["captured"] == "P"
        assert client.post("/api/position", json={"fen": chess.STARTING_FEN, "uci": "e2e5"}).status_code == 400
        assert client.post("/api/analyze", json={"pgn": "1. e4 inválido"}).status_code == 400
        assert client.get("/api/import/lichess/..evil").status_code == 400


def test_queue_deduplicates_limits_and_cancels(tmp_path, monkeypatch):
    import app.jobs as job_module

    running = threading.Event()

    def wait_for_cancel(*args, cancel, **kwargs):
        running.set()
        assert cancel.wait(5)
        raise Cancelled()

    monkeypatch.setattr(job_module, "analyze_pgn", wait_for_cancel)
    monkeypatch.setattr(job_module, "MAX_PENDING", 2)
    storage = Storage(tmp_path / "test.sqlite3")
    storage.initialize()
    jobs = Jobs(storage)
    try:
        key, _ = jobs.submit(PGN, 8, 2, False)
        assert running.wait(3)
        assert jobs.submit(PGN, 8, 2, False)[0] == key
        queued, _ = jobs.submit(PGN, 9, 2, False)
        assert jobs.get(queued)["status"] == "queued"
        with pytest.raises(QueueFull):
            jobs.submit(PGN, 10, 2, False)
        assert jobs.cancel(queued)
        assert jobs.get(queued)["status"] == "cancelled"
        assert jobs.cancel(key)
        jobs.jobs[key]["future"].result(timeout=3)
        assert jobs.get(key)["status"] == "cancelled"
        assert not storage.contains(key)
    finally:
        jobs.close()


def test_provider_serial_cache_and_rate_limit(monkeypatch):
    monkeypatch.setattr(imports, "CACHE", {})
    monkeypatch.setattr(imports, "COOLDOWN", {})
    seen = []

    def fetch(request, **kwargs):
        seen.append(request.full_url)
        if "chess.com" in request.full_url:
            raise HTTPError(request.full_url, 429, "rate limit", {"Retry-After": "90"}, None)

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self, size):
                return PGN.encode()

        return Response()

    monkeypatch.setattr(imports, "urlopen", fetch)
    assert len(imports.recent_games("lichess", "tester")) == 1
    assert len(imports.recent_games("lichess", "TESTER")) == 1
    for _ in range(2):
        with pytest.raises(imports.ProviderError) as exc:
            imports.recent_games("chesscom", "tester")
        assert exc.value.status == 429
    assert len(seen) == 2


@pytest.fixture
def stockfish():
    settings = EngineSettings.from_environment()
    if not settings.path:
        pytest.skip("Stockfish indisponível. Defina STOCKFISH_PATH para testes UCI.")
    return settings


def test_real_stockfish_interrupts_active_search(stockfish):
    signal = CancelSignal()
    with stockfish.open() as engine:
        timer = threading.Timer(0.1, signal.set)
        timer.start()
        try:
            with pytest.raises(Cancelled):
                search(engine, chess.Board(), 40, 5, signal)
            assert search(engine, chess.Board(), 6, 1)
        finally:
            timer.cancel()
            timer.join()


def test_real_stockfish_mate_loss(stockfish):
    result = analyze_pgn(MATE_PGN, depth=8, multipv=3, settings=stockfish)
    move = result["moves"][0]
    assert move["label"] == "miss" and move["missed_mate"]
    assert move["eval_text"] == "½-½"
    assert len(move["variants"]) == 3
    assert move["best_uci"] in move["exercise_moves"]
    assert result["summary"]["white"]["accuracy"] < 50


def test_real_analysis_history_exercise_and_cache(stockfish, tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKTRAIN_DB", str(tmp_path / "test.sqlite3"))
    with TestClient(app) as client:
        payload = {"pgn": MATE_PGN, "depth": 8, "multipv": 1}
        job_id = client.post("/api/analyze", json=payload).json()["job_id"]
        for _ in range(200):
            job = client.get(f"/api/analyze/{job_id}").json()
            if job["status"] in ("done", "error"):
                break
            time.sleep(0.05)
        assert job["status"] == "done", job
        row = job["result"]["moves"][0]
        assert len(row["variants"]) == 1
        response = client.post(f"/api/history/{job_id}/exercises/1", json={"uci": row["uci"]})
        assert response.json() == {"correct": False}
        response = client.post(f"/api/history/{job_id}/exercises/1", json={"uci": row["best_uci"]})
        assert response.json() == {"correct": True}
        dashboard = client.get("/api/dashboard?player=ada").json()
        assert dashboard["exercises"][0]["id"] == job_id
        assert dashboard["themes"] == [
            {"theme": "Mate perdido", "attempts": 2, "correct": 1}
        ]
        assert client.post("/api/analyze", json=payload).json()["job_id"] == job_id
    with TestClient(app) as client:
        assert client.get("/api/history").json()[0]["id"] == job_id
        assert client.get(f"/api/analyze/{job_id}").json()["result"] == job["result"]
