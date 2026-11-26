"""Uma fila limitada e um worker reutilizável por processo."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from .analysis import analyze_pgn, read_game
from .engine import AnalysisError, Cancelled, CancelSignal, EngineSettings
from .storage import digest, game_record

LOG = logging.getLogger(__name__)
MAX_PENDING = 8
TERMINAL = {"done", "cancelled", "error"}


class QueueFull(Exception):
    pass


class Jobs:
    def __init__(self, storage):
        self.storage = storage
        self.lock = Lock()
        self.jobs = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stocktrain")

    def submit(self, pgn, depth, multipv, adaptive):
        game, moves = read_game(pgn)
        record = game_record(game)
        settings = EngineSettings.from_environment()
        engine_version = None
        if settings.path:
            try:
                stat = Path(settings.path).stat()
                engine_version = (stat.st_size, stat.st_mtime_ns)
            except OSError:
                pass
        key = digest([2, record[0], record[2], depth, multipv, adaptive,
                      settings.path, settings.threads, settings.hash_mb, engine_version])
        total = len(moves) + 1
        with self.lock:
            self.jobs = {k: j for k, j in self.jobs.items() if j["status"] not in TERMINAL
                         or not j["future"].done() or time.monotonic() - j["finished"] < 3600}
            if self.storage.contains(key):
                return key, total
            job = self.jobs.get(key)
            if job and not job["future"].done():
                return key, total
            if sum(not j["future"].done() for j in self.jobs.values()) >= MAX_PENDING:
                raise QueueFull()
            for old in list(self.jobs):
                if len(self.jobs) < 50:
                    break
                if self.jobs[old]["future"].done():
                    del self.jobs[old]
            job = {"status": "queued", "done": 0, "total": total, "error": None, "cancel": CancelSignal()}
            self.jobs[key] = job
            job["future"] = self.pool.submit(self.run, key, job, record, depth, multipv, adaptive, settings)
        return key, total

    def run(self, key, job, record, depth, multipv, adaptive, settings):
        def progress(done, total):
            with self.lock:
                job.update(done=done, total=total)

        status, error = "done", None
        try:
            with self.lock:
                if job["cancel"].is_set():
                    raise Cancelled()
                job["status"] = "running"
            result = analyze_pgn(record[1], depth, progress=progress, multipv=multipv,
                                 adaptive=adaptive, cancel=job["cancel"], settings=settings)
            with self.lock:
                if job["cancel"].is_set():
                    raise Cancelled()
                self.storage.save(key, record, result)
                job.update(status="done", finished=time.monotonic())
            return
        except Cancelled:
            status = "cancelled"
        except AnalysisError as exc:
            status, error = "error", str(exc)
        except Exception:
            LOG.exception("Falha durante a análise %s", key)
            status, error = "error", "Falha interna ao processar a análise."
        with self.lock:
            job.update(status=status, error=error, finished=time.monotonic())

    def get(self, key):
        with self.lock:
            job = self.jobs.get(key)
            if job and job["status"] != "done":
                return {k: job[k] for k in ("status", "done", "total", "error")} | {"result": None}
        result = self.storage.result(key)
        if result is None:
            return None
        total = len(result["moves"]) + 1
        return {"status": "done", "done": total, "total": total, "result": result, "error": None}

    def cancel(self, key):
        with self.lock:
            job = self.jobs.get(key)
            if not job or job["status"] in TERMINAL:
                return False
            job["cancel"].set()
            if job["status"] == "queued":
                job.update(status="cancelled", finished=time.monotonic())
            return True

    def close(self):
        with self.lock:
            for job in self.jobs.values():
                job["cancel"].set()
        self.pool.shutdown(cancel_futures=True)
