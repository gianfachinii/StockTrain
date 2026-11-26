"""Configuração e execução cancelável de comandos UCI."""

import os
import shutil
import subprocess
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from threading import Event, Lock

import chess
import chess.engine


class AnalysisError(Exception):
    pass


class Cancelled(AnalysisError):
    pass


class CancelSignal(Event):
    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.stop = None

    def set(self):
        with self.lock:
            super().set()
            if self.stop:
                self.stop()

    @contextmanager
    def interrupt(self, stop):
        with self.lock:
            self.stop = stop
            if self.is_set():
                stop()
        try:
            yield
        finally:
            with self.lock:
                self.stop = None


@dataclass(frozen=True)
class EngineSettings:
    path: str | None
    threads: int
    hash_mb: int

    @classmethod
    def from_environment(cls, path: str | None = None) -> "EngineSettings":
        try:
            threads = int(os.getenv("STOCKTRAIN_THREADS", "2"))
            hash_mb = int(os.getenv("STOCKTRAIN_HASH_MB", "128"))
        except ValueError as exc:
            raise AnalysisError("Threads e Hash devem ser inteiros.") from exc
        if not 1 <= threads <= 32 or not 16 <= hash_mb <= 2048:
            raise AnalysisError("Configure Threads entre 1 e 32 e Hash entre 16 e 2048 MB.")
        return cls(path or os.getenv("STOCKFISH_PATH") or shutil.which("stockfish"), threads, hash_mb)

    @contextmanager
    def open(self):
        if not self.path:
            raise AnalysisError("Stockfish não encontrado. Defina STOCKFISH_PATH.")
        try:
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            with chess.engine.SimpleEngine.popen_uci(self.path, timeout=15, **options) as engine:
                engine.configure({"Threads": self.threads, "Hash": self.hash_mb})
                yield engine
        except (OSError, chess.engine.EngineError, TimeoutError) as exc:
            raise AnalysisError("Falha de comunicação com o Stockfish. Confira o executável e os recursos.") from exc


def search(engine, board: chess.Board, depth: int, multipv: int,
           cancel: Event | None = None, root_moves: list[chess.Move] | None = None):
    if cancel and cancel.is_set():
        raise Cancelled()
    with engine.analysis(board, chess.engine.Limit(depth=depth, time=20), multipv=multipv,
                         root_moves=root_moves, info=chess.engine.INFO_BASIC |
                         chess.engine.INFO_SCORE | chess.engine.INFO_PV) as analysis:
        interrupt = cancel.interrupt(analysis.stop) if isinstance(cancel, CancelSignal) else nullcontext()
        with interrupt:
            iterations: dict[int, dict[int, chess.engine.InfoDict]] = {}
            for info in analysis:
                if cancel and cancel.is_set():
                    raise Cancelled()
                if ("score" in info and info.get("pv")
                        and not (info.get("upperbound") or info.get("lowerbound"))):
                    lines = iterations.setdefault(info.get("depth", 0), {})
                    lines[info.get("multipv", 1)] = info
            analysis.wait()
            if cancel and cancel.is_set():
                raise Cancelled()
            for iteration in sorted(iterations, reverse=True):
                lines = iterations[iteration]
                if len(lines) == multipv:
                    return [lines[index] for index in range(1, multipv + 1)]
            return []
